import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app import main, mock, storage, worker


class WorkflowTest(unittest.TestCase):
    def setUp(self):
        self.files = tempfile.TemporaryDirectory()
        self.addCleanup(self.files.cleanup)
        root = Path(self.files.name)
        real_connection = storage.connection

        def db(*, write=False):
            return real_connection(root / "claims.db", write=write)

        self.db = db
        for obj in (main, storage, worker):
            patcher = patch.object(obj, "connection", db)
            patcher.start()
            self.addCleanup(patcher.stop)
        payment_db = patch.object(mock, "DB", root / "payments.db")
        payment_db.start()
        self.addCleanup(payment_db.stop)
        settings = patch.dict(os.environ, {
            "AUTH_MODE": "demo", "DEMO_HANDLER_TOKEN": "handler",
            "DEMO_APPROVER_TOKEN": "approver", "DEMO_OTHER_TOKEN": "other",
            "PAYOUT_MODE": "sandbox", "MOCK_TIMEOUT_CLAIM": "",
        })
        settings.start()
        self.addCleanup(settings.stop)
        provider = TestClient(mock.app)
        self.provider = provider
        claims = patch.object(main.systems, "claim", side_effect=lambda t, c: provider.get(f"/claims/{t}/{c}").raise_for_status().json())
        claims.start()
        self.addCleanup(claims.stop)
        self.api = TestClient(main.app).__enter__()
        self.addCleanup(self.api.__exit__, None, None, None)

    def request(self, route, role="handler", body=None, method="POST"):
        return self.api.request(method, route, json=body, headers={"Authorization": f"Bearer {role}"})

    def test_policy_versions_and_evidence(self):
        for claim, cents, state in (("1001", 8200, "review"), ("1002", 12500, "review"),
                                    ("1003", 0, "referred"), ("1004", 0, "ineligible")):
            result = self.request(f"/claims/CLM-{claim}/assess")
            self.assertEqual(result.status_code, 200)
            self.assertEqual((result.json()["result"]["cents"], result.json()["state"]), (cents, state))
        self.assertEqual(self.request("/claims/INVALID/assess").status_code, 404)

    def test_access_and_review(self):
        self.assertEqual(self.api.get("/ops").status_code, 401)
        self.request("/claims/CLM-1001/assess")
        path = "/claims/CLM-1001"
        self.assertEqual(self.request(path, "other", method="GET").status_code, 404)
        self.assertEqual(self.request(path + "/approve", body={"revision": 1}).status_code, 403)
        self.assertEqual(self.request(path + "/send_back", "approver", {"revision": 1}).status_code, 422)
        self.assertEqual(self.request(path + "/send_back", "approver", {"revision": 1, "note": "Verify receipt"}).status_code, 200)
        with patch.object(main.systems, "claim", side_effect=httpx.ReadTimeout("claims unavailable")):
            self.assertEqual(self.request(path + "/assess").status_code, 502)
        refreshed = self.request(path + "/assess").json()
        self.assertEqual(refreshed["note"], "Verify receipt")
        self.assertEqual(self.request(path + "/approve", "approver", {"revision": 1}).status_code, 409)
        with patch.dict(os.environ, {"PAYOUT_MODE": "shadow"}):
            self.assertEqual(self.request(path + "/approve", "approver", {"revision": 2}).status_code, 409)

    def test_timeout_after_provider_commit(self):
        base = "/claims/CLM-1002"
        self.request(base + "/assess")
        for _ in range(2):
            self.assertEqual(self.request(base + "/approve", "approver", {"revision": 1}).status_code, 200)

        def payment(key, payload):
            result = self.provider.put(f"/payments/{key}", json=payload).raise_for_status().json()
            if first and first.pop():
                raise httpx.ReadTimeout("response lost after commit")
            return result

        first = [True]
        with patch.object(main.systems, "payment", side_effect=payment):
            self.assertTrue(worker.process_one(main.systems))
            with self.db(write=True) as db:
                db.execute("UPDATE outbox SET next_at=0")
            self.assertTrue(worker.process_one(main.systems))
            self.assertFalse(worker.process_one(main.systems))
        self.assertEqual(self.request(base, method="GET").json()["state"], "paid")
        with self.db() as db:
            self.assertEqual(db.execute("SELECT count(*),sum(attempts) FROM outbox").fetchone()[:], (1, 2))
        import sqlite3
        with sqlite3.connect(mock.DB) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM payments").fetchone()[0], 1)

    def test_reclaim_expired_worker_lease(self):
        base = "/claims/CLM-1001"
        self.request(base + "/assess")
        self.request(base + "/approve", "approver", {"revision": 1})
        with self.db(write=True) as db:
            db.execute("UPDATE outbox SET state='processing',lease='dead-worker',next_at=0")
        with patch.object(main.systems, "payment", return_value={"receipt": "test"}):
            self.assertTrue(worker.process_one(main.systems))
        self.assertEqual(self.request(base, method="GET").json()["state"], "paid")
