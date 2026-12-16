"""Tenant-partitioned corpus store.

Each tenant's evidence lives in its own file, ``<data_dir>/<tenant>/corpus.json``,
so isolation is enforced by storage layout as well as by query filters. Corpora
are validated against :mod:`app.schema` on load and cached until the file changes.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from app.schema import TENANT_RE, Corpus, Document, Fact, Role


class CorpusError(Exception):
    """The corpus exists but cannot be served (missing permissions, invalid data)."""


class TenantNotFound(Exception):
    """No corpus has been provisioned for the tenant."""


@dataclass(frozen=True)
class View:
    """The slice of a tenant corpus that one role is entitled to see."""

    tenant: str
    documents: dict[str, Document]
    facts: tuple[Fact, ...]

    @classmethod
    def for_role(cls, corpus: Corpus, role: Role) -> View:
        docs = {d.doc_id: d for d in corpus.documents if role in d.allowed_roles}
        return cls(corpus.tenant, docs, tuple(f for f in corpus.facts if f.doc_id in docs))


class CorpusStore:
    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self._cache: dict[str, tuple[int, Corpus]] = {}
        self._lock = threading.Lock()

    def _path(self, tenant: str) -> Path:
        if not TENANT_RE.fullmatch(tenant):
            raise TenantNotFound(tenant)
        path = (self.root / tenant / "corpus.json").resolve()
        if path.parent.parent != self.root:  # defence in depth against traversal
            raise TenantNotFound(tenant)
        return path

    def tenants(self) -> list[str]:
        if not self.root.is_dir():
            raise CorpusError(f"data directory {self.root} does not exist")
        return sorted(p.parent.name for p in self.root.glob("*/corpus.json"))

    def get(self, tenant: str) -> Corpus:
        path = self._path(tenant)
        try:
            stamp = path.stat().st_mtime_ns
        except FileNotFoundError as exc:
            raise TenantNotFound(tenant) from exc
        except OSError as exc:
            raise CorpusError(str(exc)) from exc
        with self._lock:
            cached = self._cache.get(tenant)
            if cached and cached[0] == stamp:
                return cached[1]
        try:
            corpus = Corpus.model_validate_json(path.read_bytes())
        except (OSError, ValidationError) as exc:
            raise CorpusError(f"corpus for tenant {tenant!r} is invalid: {exc}") from exc
        if corpus.tenant != tenant:
            raise CorpusError(f"corpus at {path} declares tenant {corpus.tenant!r}")
        with self._lock:
            self._cache[tenant] = (stamp, corpus)
        return corpus

    def invalidate(self, tenant: str | None = None) -> None:
        with self._lock:
            if tenant is None:
                self._cache.clear()
            else:
                self._cache.pop(tenant, None)

    def check_all(self) -> int:
        """Validate every provisioned corpus; returns the tenant count or raises CorpusError."""
        tenants = self.tenants()
        if not tenants:
            raise CorpusError("no tenant corpora are provisioned")
        for tenant in tenants:
            self.get(tenant)
        return len(tenants)
