import shutil
import unittest

from app.corpus import CorpusError, CorpusStore, TenantNotFound
from tests.helpers import make_data_dir


class CorpusStoreTests(unittest.TestCase):
    def setUp(self):
        self.data = make_data_dir()
        self.addCleanup(shutil.rmtree, self.data, ignore_errors=True)
        self.store = CorpusStore(self.data)

    def test_rejects_traversal_and_unknown_tenants(self):
        for tenant in ("../northstar", "Northstar", "a", "northstar/../other", "missing-tenant"):
            with self.subTest(tenant=tenant), self.assertRaises(TenantNotFound):
                self.store.get(tenant)

    def test_cache_refreshes_when_file_changes(self):
        first = self.store.get("northstar")
        self.assertIs(self.store.get("northstar"), first)
        path = self.data / "northstar" / "corpus.json"
        path.write_text(path.read_text().replace("USD 150 million", "USD 150.0 million"))
        self.store.invalidate("northstar")
        self.assertIsNot(self.store.get("northstar"), first)

    def test_tenant_declared_in_file_must_match_directory(self):
        shutil.copytree(self.data / "other", self.data / "impostor")
        with self.assertRaises(CorpusError):
            self.store.get("impostor")

    def test_missing_or_empty_data_directory(self):
        with self.assertRaises(CorpusError):
            CorpusStore(self.data / "nope").check_all()
        (self.data / "empty").mkdir()
        with self.assertRaises(CorpusError):
            CorpusStore(self.data / "empty").check_all()


if __name__ == "__main__":
    unittest.main()
