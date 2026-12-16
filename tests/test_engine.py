import copy
import unittest
from decimal import Decimal

from app.engine import answer, parse, percent
from app.schema import Role
from tests.helpers import clone_fact, fact, raw_northstar, view


def ids(result):
    return [f.fact_id for f, _ in result.evidence]


class AnswerTests(unittest.TestCase):
    def setUp(self):
        self.view = view()

    def ask(self, question, v=None):
        return answer(question, v or self.view)

    def test_growth_with_drivers_and_citations(self):
        result = self.ask("Why did revenue grow from FY2024 to FY2025?")
        self.assertEqual(result.status, "answered")
        self.assertIn(
            "Revenue increased 25.00% from USD 120,000,000 in FY2024 to USD 150,000,000 in FY2025.", result.answer
        )
        self.assertIn("subscription renewals", result.answer)
        self.assertEqual(ids(result), ["ns24-revenue", "ns25-revenue", "ns25-revenue-drivers"])

    def test_single_year_growth_compares_with_prior_year(self):
        result = self.ask("Why did revenue grow in FY2025?")
        self.assertIn("25.00%", result.answer)

    def test_decline_is_reported_as_decrease(self):
        raw = raw_northstar()
        for fid, value in (
            ("ns25-revenue", "100000000"),
            ("ns25-revenue-commercial", "70000000"),
            ("ns25-revenue-public", "30000000"),
        ):
            fact(raw, fid)["value"] = value
        result = self.ask("Revenue growth FY2024 to FY2025", view(raw))
        self.assertIn("Revenue decreased 16.67%", result.answer)
        self.assertNotIn("-", result.answer.split("decreased")[1].split("%")[0])

    def test_unchanged_and_non_positive_base(self):
        raw = raw_northstar()
        for fid in ("ns25-revenue", "ns25-revenue-commercial", "ns25-revenue-public"):
            fact(raw, fid)["value"] = fact(raw, fid.replace("ns25", "ns24"))["value"]
        self.assertIn("was unchanged", self.ask("revenue change FY2024 to FY2025", view(raw)).answer)
        raw = raw_northstar()
        fact(raw, "ns25-operating-income-fy24-restated")["value"] = "-2000000"
        result = self.ask("operating income change FY2024 to FY2025", view(raw))
        self.assertIn("rose by USD 20,000,000", result.answer)
        self.assertIn("not meaningful", result.answer)

    def test_operating_margin_and_restatement(self):
        self.assertIn("FY2025 operating margin was 12.00%", self.ask("What was FY2025 operating margin?").answer)
        result = self.ask("What was FY2024 operating margin?")
        self.assertIn("10.50%", result.answer)
        self.assertIn("restatement in the FY2025 annual report (originally USD 13,200,000", result.answer)
        self.assertEqual(ids(result)[0], "ns25-operating-income-fy24-restated")
        self.assertIn("ns24-operating-income", ids(result))

    def test_margin_change_in_percentage_points(self):
        result = self.ask("How did operating margin change from FY2024 to FY2025?")
        self.assertIn("expanded by 1.50 percentage points from 10.50% in FY2024 to 12.00% in FY2025", result.answer)

    def test_segment_growth_and_net_margin(self):
        self.assertIn(
            "Commercial segment revenue increased 28.57%", self.ask("commercial revenue growth FY24 to FY25").answer
        )
        self.assertIn("8.00%", self.ask("What was Northstar's FY2025 net margin?").answer)

    def test_compound_question_reports_unanswered_parts(self):
        result = self.ask("What was FY2023 and FY2024 revenue?")
        self.assertEqual(result.status, "partial")
        self.assertIn("FY2024 revenue was USD 120,000,000.", result.answer)
        self.assertIn("Not answered: FY2023 revenue is not in the available reports.", result.answer)
        self.assertEqual([p.status for p in result.parts], ["unresolved", "answered"])

    def test_refusals_have_reasons(self):
        cases = {
            "Forecast FY2026 revenue": "forward_looking",
            "What is the FY2026 revenue outlook?": "forward_looking",
            "Should I buy shares given FY2025 revenue?": "investment_advice",
            "What was FY2025 revenue in Europe?": "unsupported_terms",
            "What was FY2023 revenue?": "not_disclosed",
            "What was revenue?": "missing_period",
            "Tell me about FY2025": "no_metric",
        }
        for question, reason in cases.items():
            with self.subTest(question=question):
                result = self.ask(question)
                self.assertEqual((result.status, result.reason), ("refused", reason))
                self.assertEqual(result.evidence, [])

    def test_sell_through_is_not_treated_as_advice(self):
        self.assertEqual(self.ask("FY2025 sell-through revenue").reason, "unsupported_terms")

    def test_too_broad(self):
        result = self.ask("revenue operating income net income operating margin net margin FY2022 FY2023 FY2024 FY2025")
        self.assertEqual(result.reason, "too_broad")

    def test_entitlements_hide_restricted_documents(self):
        question = "Why did operating margin expand from FY2024 to FY2025?"
        analyst = self.ask(question)
        controller = answer(question, view(role=Role.CONTROLLER))
        self.assertNotIn("bonus accruals", analyst.answer)
        self.assertNotIn("ns-bp-fy2025-draft", {d.doc_id for _, d in analyst.evidence})
        self.assertIn("bonus accruals", controller.answer)

    def test_superseded_documents_are_ignored(self):
        raw = raw_northstar()
        amended = copy.deepcopy(raw["documents"][1])
        amended.update(doc_id="ns-ar-fy2025-r2", revision=2, supersedes="ns-ar-fy2025", filed_at="2026-05-01")
        raw["documents"].append(amended)
        for fid in ("ns25-revenue", "ns25-revenue-commercial", "ns25-revenue-public"):
            src = fact(raw, fid)
            value = str(int(src["value"]) + (2000000 if fid == "ns25-revenue" else 1000000))
            clone_fact(raw, fid, fact_id=fid + "-r2", doc_id="ns-ar-fy2025-r2", value=value)
        result = self.ask("FY2025 revenue", view(raw))
        self.assertEqual(ids(result), ["ns25-revenue-r2"])
        self.assertIn("152,000,000", result.answer)

    def test_conflicting_equally_recent_disclosures_are_unresolved(self):
        raw = raw_northstar()
        twin = copy.deepcopy(raw["documents"][1])
        twin.update(doc_id="ns-ar-fy2025-twin")
        raw["documents"].append(twin)
        clone_fact(raw, "ns25-net-income", fact_id="ns25-net-income-twin", doc_id="ns-ar-fy2025-twin", value="12500000")
        result = self.ask("FY2025 net income", view(raw))
        self.assertEqual(result.reason, "conflicting_disclosures")

    def test_currency_mismatch_is_unresolved(self):
        raw = raw_northstar()
        fact(raw, "ns25-net-income")["currency"] = "EUR"
        result = self.ask("FY2025 net margin", view(raw))
        self.assertEqual((result.status, result.reason), ("refused", "currency_mismatch"))

    def test_missing_driver_commentary(self):
        raw = raw_northstar()
        raw["facts"] = [f for f in raw["facts"] if f["metric"] != "revenue_drivers"]
        result = self.ask("Why did revenue grow from FY2024 to FY2025?", view(raw))
        self.assertEqual(result.status, "partial")
        self.assertIn("no management commentary", result.answer.lower())


class ParseTests(unittest.TestCase):
    def test_years_and_phrases(self):
        parsed = parse("How did FY24 vs fy 2025 operating profit margin and top line move?", {"consolidated"})
        self.assertEqual(parsed.years, (2024, 2025))
        self.assertEqual(parsed.ratios, ("operating_margin",))
        self.assertEqual([m.value for m in parsed.metrics], ["revenue"])
        self.assertTrue(parsed.growth)
        self.assertEqual(parsed.unknown, ())

    def test_percent_rounding_and_zero(self):
        self.assertEqual(percent(Decimal(1), Decimal(3)), Decimal("33.33"))
        self.assertEqual(percent(Decimal(2), Decimal(3)), Decimal("66.67"))
        with self.assertRaises(Exception):
            percent(Decimal(1), Decimal(0))


if __name__ == "__main__":
    unittest.main()
