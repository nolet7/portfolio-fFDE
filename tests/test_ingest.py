import contextlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from app.ingest import main
from tests.helpers import ROOT, make_data_dir

HEADER = "fact_id,fiscal_year,metric,segment,basis,value,currency,page,printed_page,text,confidence\n"


def run(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = main(list(args))
        except SystemExit as exc:
            code = exc.code if isinstance(exc.code, int) else 1
            err.write(str(exc.code))
    return code, out.getvalue() + err.getvalue()


class IngestTests(unittest.TestCase):
    def setUp(self):
        self.data = make_data_dir()
        self.work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        self.pdf = self.work / "fy2026.pdf"
        self.pdf.write_bytes(b"%PDF-1.7 synthetic")
        meta = {
            "doc_id": "ns-ar-fy2026",
            "title": "FY2026 annual report",
            "fiscal_year": 2026,
            "period_end": "2026-12-31",
            "filed_at": "2027-03-12",
            "revision": 1,
            "supersedes": None,
            "classification": "internal",
            "allowed_roles": ["analyst", "controller"],
            "file": str(self.pdf),
        }
        self.meta = self.work / "meta.json"
        self.meta.write_text(json.dumps(meta))

    def importer(self, rows):
        csv_path = self.work / "facts.csv"
        csv_path.write_text(HEADER + rows)
        return run(
            "import-facts",
            "--data-dir",
            str(self.data),
            "--tenant",
            "northstar",
            "--doc-id",
            "ns-ar-fy2026",
            "--csv",
            str(csv_path),
            "--extracted-by",
            "parser@x",
            "--reviewed-by",
            "lead@x",
            "--register-from",
            str(self.meta),
        )

    def test_validate_checked_in_data(self):
        code, output = run("validate", str(ROOT / "data" / "tenants"))
        self.assertEqual(code, 0, output)
        self.assertIn("northstar: 3 documents", output)

    def test_import_registers_document_and_facts(self):
        code, output = self.importer(
            "ns26-revenue,2026,revenue,,,180000000,USD,20,18,FY2026 consolidated revenue was USD 180 million.,0.98\n"
        )
        self.assertEqual(code, 0, output)
        corpus = json.loads((self.data / "northstar" / "corpus.json").read_text())
        doc = next(d for d in corpus["documents"] if d["doc_id"] == "ns-ar-fy2026")
        self.assertEqual(len(doc["sha256"]), 64)
        self.assertEqual(corpus["facts"][-1]["extraction"]["method"], "table_parser")

    def test_invalid_import_leaves_corpus_untouched(self):
        path = self.data / "northstar" / "corpus.json"
        before = path.read_bytes()
        code, output = self.importer("ns26-revenue,2026,revenue,,,180000000.5x,USD,20,18,Broken value row here.,1\n")
        self.assertNotEqual(code, 0)
        self.assertIn("nothing written", output)
        self.assertEqual(path.read_bytes(), before)

    def test_missing_columns(self):
        csv_path = self.work / "bad.csv"
        csv_path.write_text("fact_id,value\n")
        code, output = run(
            "import-facts",
            "--data-dir",
            str(self.data),
            "--tenant",
            "northstar",
            "--doc-id",
            "x",
            "--csv",
            str(csv_path),
            "--extracted-by",
            "a",
            "--reviewed-by",
            "b",
        )
        self.assertNotEqual(code, 0)
        self.assertIn("missing columns", output)

    def test_validate_reports_invalid_corpus(self):
        (self.data / "other" / "corpus.json").write_text("{}")
        code, output = run("validate", str(self.data))
        self.assertEqual(code, 1)
        self.assertIn("INVALID", output)

    def test_published_schema_is_current(self):
        code, output = run("schema", str(ROOT / "schema" / "corpus.schema.json"), "--check")
        self.assertEqual(code, 0, output)


if __name__ == "__main__":
    unittest.main()


class DemoKitTests(unittest.TestCase):
    """The FY2023 demo import must keep working against the shipped corpus."""

    def test_demo_import_validates_and_answers(self):
        from app.corpus import CorpusStore, View
        from app.engine import answer
        from app.ingest import sha256_file
        from app.schema import Role

        data = make_data_dir()
        self.addCleanup(shutil.rmtree, data, ignore_errors=True)
        demo = ROOT / "demo" / "fy2023"
        meta = json.loads((demo / "document.json").read_text())
        meta["file"] = str(ROOT / meta["file"])
        meta_path = data / "meta.json"
        meta_path.write_text(json.dumps(meta))
        code, output = run(
            "import-facts",
            "--data-dir",
            str(data),
            "--tenant",
            "northstar",
            "--doc-id",
            "ns-ar-fy2023",
            "--csv",
            str(demo / "facts.csv"),
            "--register-from",
            str(meta_path),
            "--extracted-by",
            "table-parser@northstar.example",
            "--reviewed-by",
            "fpa-lead@northstar.example",
        )
        self.assertEqual(code, 0, output)
        corpus = CorpusStore(data).get("northstar")
        doc = corpus.document("ns-ar-fy2023")
        self.assertEqual(doc.sha256, sha256_file(demo / "northstar-fy2023-annual-report.pdf"))
        result = answer("How did revenue change from FY2023 to FY2025?", View.for_role(corpus, Role.ANALYST))
        self.assertIn("increased 50.00%", result.answer)
