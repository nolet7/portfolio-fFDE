import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from app.engine import answer, retrieve
from app.main import app, REPORTS


class FinanceTests(unittest.TestCase):
    def setUp(self):
        self.rows = json.loads(REPORTS.read_text())

    def test_growth_and_citations(self):
        result = answer("Why did revenue grow? Explain revenue growth from FY2024 to FY2025.", self.rows, "northstar")
        self.assertIn("25.00%", result["answer"])
        self.assertEqual({source["page"] for source in result["sources"]}, {8, 18, 20})

    def test_operating_margin(self):
        self.assertIn("12.00%", answer("What was FY2025 operating margin?", self.rows, "northstar")["answer"])

    def test_tenant_isolation_and_refusal(self):
        self.assertTrue(all(row["tenant"] == "northstar" for row in retrieve("FY2025 revenue", self.rows, "northstar")))
        for question in ("Forecast FY2025 revenue", "What was FY2023 revenue?", "What was FY2025 revenue in Europe?"):
            self.assertEqual("refused", answer(question, self.rows, "northstar")["status"])

    def test_missing_corpus_and_invalid_input(self):
        client = TestClient(app)
        self.assertEqual(client.post("/ask", json={"question": "FY2025 revenue"}).status_code, 401)
        with patch.dict(os.environ, {"AUTH_MODE": "demo", "DEMO_HANDLER_TOKEN": "test-handler"}):
            client.headers["Authorization"] = "Bearer test-handler"
            self.assertEqual(client.post("/ask", json={"question": "   "}).status_code, 422)
            self.assertEqual(client.post("/ask", json={"question": "FY2025 revenue"}).json()["status"], "answered")
            with patch("app.main.REPORTS", Path("/missing-finance-corpus.json")):
                self.assertEqual(client.get("/health").status_code, 503)
                self.assertEqual(client.post("/ask", json={"question": "FY2025 revenue"}).status_code, 503)
