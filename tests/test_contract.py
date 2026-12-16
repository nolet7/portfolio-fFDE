import json
import shutil
import unittest

from app.main import create_app
from tests.helpers import ROOT, make_data_dir, settings

SPEC = ROOT / "docs" / "openapi.json"


def current_spec() -> dict:
    data = make_data_dir()
    try:
        return create_app(settings(data)).openapi()
    finally:
        shutil.rmtree(data, ignore_errors=True)


class ContractTests(unittest.TestCase):
    def test_openapi_matches_published_contract(self):
        published = json.loads(SPEC.read_text())
        self.assertEqual(
            current_spec(), published, "API changed: run `python -m tests.test_contract --write` and review the diff"
        )

    def test_versioned_paths(self):
        paths = set(json.loads(SPEC.read_text())["paths"])
        self.assertTrue({"/v1/ask", "/v1/documents", "/v1/admin/reload", "/livez", "/readyz"} <= paths)


if __name__ == "__main__":
    import sys

    if "--write" in sys.argv:
        SPEC.parent.mkdir(exist_ok=True)
        SPEC.write_text(json.dumps(current_spec(), indent=2, sort_keys=True) + "\n")
        print(f"wrote {SPEC}")
    else:
        unittest.main()
