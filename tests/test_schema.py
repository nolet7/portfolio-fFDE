import copy
import unittest

from pydantic import ValidationError

from app.schema import Corpus
from tests.helpers import clone_fact, fact, raw_northstar


class SchemaTests(unittest.TestCase):
    def assertInvalid(self, raw, message):
        with self.assertRaises(ValidationError) as ctx:
            Corpus.model_validate(raw)
        self.assertIn(message, str(ctx.exception))

    def test_checked_in_corpus_is_valid(self):
        corpus = Corpus.model_validate(raw_northstar())
        self.assertEqual(corpus.tenant, "northstar")
        self.assertGreaterEqual(len(corpus.facts), 10)

    def test_float_values_are_rejected(self):
        raw = raw_northstar()
        fact(raw, "ns25-revenue")["value"] = 150000000.0
        self.assertInvalid(raw, "decimal string")

    def test_numeric_fact_needs_currency(self):
        raw = raw_northstar()
        del fact(raw, "ns25-revenue")["currency"]
        self.assertInvalid(raw, "requires value and currency")

    def test_narrative_fact_cannot_carry_value(self):
        raw = raw_northstar()
        fact(raw, "ns25-revenue-drivers").update(value="1", currency="USD")
        self.assertInvalid(raw, "must not carry value")

    def test_duplicate_ids_and_unknown_documents(self):
        raw = raw_northstar()
        clone_fact(raw, "ns25-revenue-drivers")
        self.assertInvalid(raw, "duplicate fact_id")
        raw = raw_northstar()
        clone_fact(raw, "ns25-revenue-drivers", fact_id="orphan-fact", doc_id="missing-doc")
        self.assertInvalid(raw, "unknown document")
        raw = raw_northstar()
        raw["documents"].append(copy.deepcopy(raw["documents"][0]))
        self.assertInvalid(raw, "duplicate doc_id")

    def test_duplicate_numeric_fact_in_one_document(self):
        raw = raw_northstar()
        clone_fact(raw, "ns25-revenue", fact_id="ns25-revenue-dup", value="151000000")
        self.assertInvalid(raw, "duplicate numeric fact")

    def test_report_cannot_disclose_later_year(self):
        raw = raw_northstar()
        clone_fact(raw, "ns24-revenue", fact_id="ns24-future", fiscal_year=2025)
        self.assertInvalid(raw, "later fiscal year")

    def test_segments_must_reconcile_to_consolidated(self):
        raw = raw_northstar()
        fact(raw, "ns25-revenue-public")["value"] = "50000000"
        self.assertInvalid(raw, "sum to")

    def test_supersession_rules(self):
        raw = raw_northstar()
        amended = copy.deepcopy(raw["documents"][1])
        amended.update(doc_id="ns-ar-fy2025-amended", supersedes="ns-ar-fy2024", revision=2)
        raw["documents"].append(amended)
        self.assertInvalid(raw, "earlier revision of the same fiscal year")

    def test_four_eyes_review_and_filing_dates(self):
        raw = raw_northstar()
        extraction = fact(raw, "ns25-revenue")["extraction"]
        extraction["reviewed_by"] = extraction["extracted_by"]
        self.assertInvalid(raw, "four-eyes")
        raw = raw_northstar()
        raw["documents"][0]["filed_at"] = "2024-06-01"
        self.assertInvalid(raw, "filed_at precedes period_end")

    def test_unknown_fields_are_rejected(self):
        raw = raw_northstar()
        fact(raw, "ns25-revenue")["unexpected"] = True
        self.assertInvalid(raw, "Extra inputs are not permitted")


if __name__ == "__main__":
    unittest.main()
