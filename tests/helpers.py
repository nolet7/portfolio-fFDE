from __future__ import annotations

import copy
import json
import shutil
import tempfile
from pathlib import Path
from typing import Any

from app.config import Settings
from app.corpus import View
from app.schema import Corpus, Role

ROOT = Path(__file__).resolve().parents[1]
NORTHSTAR = ROOT / "data" / "tenants" / "northstar" / "corpus.json"
OTHER = Path(__file__).with_name("fixtures") / "tenants" / "other" / "corpus.json"

ANALYST = "analyst-token-0123456789"
CONTROLLER = "controller-token-0123456789"
OTHER_ANALYST = "other-tenant-token-0123456789"


def raw_northstar() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(NORTHSTAR.read_text())
    return data


def corpus(raw: dict[str, Any] | None = None) -> Corpus:
    return Corpus.model_validate(raw if raw is not None else raw_northstar())


def view(raw: dict[str, Any] | None = None, role: Role = Role.ANALYST) -> View:
    return View.for_role(corpus(raw), role)


def fact(raw: dict[str, Any], fact_id: str) -> dict[str, Any]:
    return next(f for f in raw["facts"] if f["fact_id"] == fact_id)


def clone_fact(raw: dict[str, Any], source_id: str, **changes: Any) -> dict[str, Any]:
    new = copy.deepcopy(fact(raw, source_id))
    new.update(changes)
    raw["facts"].append(new)
    return new


def make_data_dir() -> Path:
    root = Path(tempfile.mkdtemp(prefix="northstar-data-"))
    for source in (NORTHSTAR, OTHER):
        target = root / source.parent.name
        target.mkdir()
        shutil.copy(source, target / "corpus.json")
    return root


def settings(data_dir: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "env": "test",
        "auth_mode": "demo",
        "data_dir": data_dir,
        "demo_tokens": {
            ANALYST: ("analyst", "northstar"),
            CONTROLLER: ("controller", "northstar"),
            OTHER_ANALYST: ("analyst", "other"),
        },
        "log_level": "WARNING",
    }
    values.update(overrides)
    return Settings(**values)


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}
