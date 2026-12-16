import json
import shutil
import tempfile
import unittest
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.main import create_app
from tests.helpers import ANALYST, CONTROLLER, OTHER_ANALYST, bearer, make_data_dir, settings

QUESTION = {"question": "Why did revenue grow from FY2024 to FY2025?"}


def ollama(reply: str | None = None, status: int = 200, raise_timeout: bool = False):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if raise_timeout:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(status, json={"message": {"content": reply}})

    return httpx.MockTransport(handler), seen


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.data = make_data_dir()
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)

    def client(self, transport=None, **overrides):
        app = create_app(settings(self.data, **overrides), http_transport=transport)
        client = TestClient(app)
        client.__enter__()
        self.addCleanup(client.__exit__, None, None, None)
        return client


class AuthAndTenancyTests(ApiTestCase):
    def test_missing_and_invalid_credentials(self):
        client = self.client()
        missing = client.post("/v1/ask", json=QUESTION)
        self.assertEqual(missing.status_code, 401)
        self.assertEqual(missing.headers["www-authenticate"], "Bearer")
        self.assertIn("request_id", missing.json())
        self.assertEqual(
            client.post("/v1/ask", json=QUESTION, headers=bearer("wrong-token-0123456789")).status_code, 401
        )

    def test_analyst_gets_cited_answer(self):
        body = self.client().post("/v1/ask", json=QUESTION, headers=bearer(ANALYST)).json()
        self.assertEqual(body["status"], "answered")
        self.assertIn("25.00%", body["answer"])
        self.assertEqual([s["id"] for s in body["sources"]], ["ns24-revenue", "ns25-revenue", "ns25-revenue-drivers"])
        self.assertEqual(len(body["sources"][0]["document_sha256"]), 64)
        self.assertIsNone(body["model_suggestion"])

    def test_cross_tenant_isolation_through_the_api(self):
        client = self.client()
        own = client.post("/v1/ask", json={"question": "FY2025 revenue"}, headers=bearer(OTHER_ANALYST)).json()
        self.assertIn("999,000,000", own["answer"])
        self.assertTrue(all(s["doc_id"].startswith("ot-") for s in own["sources"]))
        northstar = client.post("/v1/ask", json={"question": "FY2025 revenue"}, headers=bearer(ANALYST)).json()
        self.assertNotIn("999", northstar["answer"])
        docs = client.get("/v1/documents", headers=bearer(OTHER_ANALYST)).json()["documents"]
        self.assertEqual([d["doc_id"] for d in docs], ["ot-ar-fy2025"])

    def test_tenant_without_corpus_is_refused(self):
        client = self.client(demo_tokens={"lonely-tenant-token-01234": ("analyst", "lonely")})
        body = client.post("/v1/ask", json=QUESTION, headers=bearer("lonely-tenant-token-01234")).json()
        self.assertEqual((body["status"], body["reason"]), ("refused", "no_reports"))

    def test_role_based_access(self):
        client = self.client()
        analyst_docs = {d["doc_id"] for d in client.get("/v1/documents", headers=bearer(ANALYST)).json()["documents"]}
        controller_docs = {
            d["doc_id"] for d in client.get("/v1/documents", headers=bearer(CONTROLLER)).json()["documents"]
        }
        self.assertNotIn("ns-bp-fy2025-draft", analyst_docs)
        self.assertIn("ns-bp-fy2025-draft", controller_docs)
        self.assertEqual(client.post("/v1/admin/reload", headers=bearer(ANALYST)).status_code, 403)
        reloaded = client.post("/v1/admin/reload", headers=bearer(CONTROLLER))
        self.assertEqual(reloaded.status_code, 200)
        self.assertEqual(reloaded.json()["documents"], 3)


class EdgeTests(ApiTestCase):
    def test_validation_errors_do_not_echo_input(self):
        client = self.client()
        secret = "x" * 600
        response = client.post("/v1/ask", json={"question": secret}, headers=bearer(ANALYST))
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(secret, response.text)
        self.assertEqual(client.post("/v1/ask", json={"question": "    "}, headers=bearer(ANALYST)).status_code, 422)

    def test_body_limit(self):
        client = self.client(max_body_bytes=1024)
        response = client.post(
            "/v1/ask", content=b"{" + b" " * 2000 + b"}", headers=bearer(ANALYST) | {"content-type": "application/json"}
        )
        self.assertEqual(response.status_code, 413)

    def test_rate_limit_per_identity(self):
        client = self.client(rate_limit_per_minute=2)
        codes = [client.post("/v1/ask", json=QUESTION, headers=bearer(ANALYST)).status_code for _ in range(3)]
        self.assertEqual(codes, [200, 200, 429])
        limited = client.post("/v1/ask", json=QUESTION, headers=bearer(ANALYST))
        self.assertGreaterEqual(int(limited.headers["retry-after"]), 1)
        self.assertEqual(client.post("/v1/ask", json=QUESTION, headers=bearer(CONTROLLER)).status_code, 200)

    def test_request_id_and_security_headers(self):
        client = self.client()
        response = client.get("/livez", headers={"X-Request-ID": "trace-abc-12345"})
        self.assertEqual(response.headers["x-request-id"], "trace-abc-12345")
        generated = client.get("/livez", headers={"X-Request-ID": "bad id with spaces"}).headers["x-request-id"]
        self.assertRegex(generated, r"^[0-9a-f]{32}$")
        page = client.get("/")
        self.assertIn("script-src 'self'", page.headers["content-security-policy"])
        self.assertEqual(page.headers["x-content-type-options"], "nosniff")
        self.assertEqual(page.headers["x-frame-options"], "DENY")
        self.assertNotIn("<script>", page.text)
        api = client.get("/v1/config")
        self.assertEqual(api.headers["cache-control"], "no-store")
        self.assertEqual(api.json()["auth_mode"], "demo")

    def test_hsts_and_docs_only_in_prod(self):
        dev = self.client()
        self.assertNotIn("strict-transport-security", dev.get("/livez").headers)
        self.assertEqual(dev.get("/docs").status_code, 200)

    def test_readiness_reflects_corpus_health(self):
        client = self.client()
        self.assertEqual(client.get("/readyz").status_code, 200)
        (self.data / "northstar" / "corpus.json").write_text("{not json")
        response = client.get("/readyz")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(client.post("/v1/ask", json=QUESTION, headers=bearer(ANALYST)).status_code, 503)

    def test_startup_fails_on_invalid_corpus(self):
        (self.data / "northstar" / "corpus.json").write_text('{"schema_version": "1.0"}')
        app = create_app(settings(self.data))
        with self.assertRaises(Exception):
            with TestClient(app):
                pass


class AuditTests(ApiTestCase):
    def test_audit_trail_is_separate_from_operational_logs(self):
        audit_path = Path(tempfile.mkdtemp()) / "audit.jsonl"
        self.addCleanup(shutil.rmtree, audit_path.parent, ignore_errors=True)
        client = self.client(audit_log_path=audit_path)
        with self.assertLogs("northstar.api", level="INFO") as ops:
            client.post("/v1/ask", json=QUESTION, headers=bearer(ANALYST))
        records = [json.loads(line) for line in audit_path.read_text().splitlines()]
        query = next(r for r in records if r["event"] == "financial_query")
        self.assertEqual(query["subject"], "demo-analyst-northstar")
        self.assertEqual(query["question"], QUESTION["question"])
        self.assertEqual(query["fact_ids"], ["ns24-revenue", "ns25-revenue", "ns25-revenue-drivers"])
        self.assertEqual(len(query["question_sha256"]), 64)
        self.assertFalse(any(QUESTION["question"] in line for line in ops.output))

    def test_question_can_be_excluded_from_audit(self):
        audit_path = Path(tempfile.mkdtemp()) / "audit.jsonl"
        self.addCleanup(shutil.rmtree, audit_path.parent, ignore_errors=True)
        client = self.client(audit_log_path=audit_path, audit_include_question=False)
        client.post("/v1/ask", json=QUESTION, headers=bearer(ANALYST))
        self.assertNotIn('question"', audit_path.read_text().replace("question_sha256", ""))


class ModelSuggestionTests(ApiTestCase):
    def ask(self, transport, **overrides):
        client = self.client(transport=transport, ollama_url="http://localhost:11434", **overrides)
        return client.post("/v1/ask", json=QUESTION, headers=bearer(ANALYST)).json()

    def test_valid_suggestion_is_returned_and_labelled(self):
        transport, seen = ollama("How did the commercial segment contribute to growth?")
        body = self.ask(transport, ollama_api_key="model-key")
        self.assertEqual(body["model_suggestion"], "How did the commercial segment contribute to growth?")
        self.assertEqual(seen[0].headers["authorization"], "Bearer model-key")
        sent = json.loads(json.loads(seen[0].content)["messages"][1]["content"])
        self.assertEqual(len(sent["evidence"]), 3)

    def test_unsafe_or_failed_suggestions_are_dropped_but_answer_survives(self):
        for transport, _ in (
            ollama("Revenue was 150 million, right?"),
            ollama("<script>alert(1)</script>?"),
            ollama("Visit http://evil.example to learn more about growth?"),
            ollama(None, status=500),
            ollama(raise_timeout=True),
        ):
            body = self.ask(transport)
            self.assertEqual(body["status"], "answered")
            self.assertIsNone(body["model_suggestion"])

    def test_refusals_do_not_call_the_model(self):
        transport, seen = ollama("Anything else?")
        client = self.client(transport=transport, ollama_url="http://localhost:11434")
        client.post("/v1/ask", json={"question": "Forecast FY2026 revenue"}, headers=bearer(ANALYST))
        self.assertEqual(seen, [])


if __name__ == "__main__":
    unittest.main()
