"""Corpus tooling: validate, register source documents, import reviewed table facts.

Examples::

    python -m app.ingest validate data/tenants
    python -m app.ingest schema schema/corpus.schema.json --check
    python -m app.ingest register-document --data-dir data/tenants --tenant northstar \\
        --file reports/fy2026.pdf --doc-id ns-ar-fy2026 --title "FY2026 annual report" \\
        --fiscal-year 2026 --period-end 2026-12-31 --filed-at 2027-03-12 --classification internal \\
        --roles analyst,controller
    python -m app.ingest import-facts --data-dir data/tenants --tenant northstar --doc-id ns-ar-fy2026 \\
        --csv extracted/fy2026.csv --extracted-by parser@northstar.example --reviewed-by lead@northstar.example

Every write validates the complete corpus first and replaces the file atomically,
so a bad import can never leave a half-written or invalid corpus behind.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from app.corpus import CorpusError, CorpusStore
from app.schema import TENANT_RE, Corpus, corpus_json_schema

CSV_COLUMNS = (
    "fact_id",
    "fiscal_year",
    "metric",
    "segment",
    "basis",
    "value",
    "currency",
    "page",
    "printed_page",
    "text",
    "confidence",
)


def _corpus_path(data_dir: Path, tenant: str) -> Path:
    if not TENANT_RE.fullmatch(tenant):
        raise SystemExit(f"invalid tenant id {tenant!r}")
    return data_dir / tenant / "corpus.json"


def _load_raw(path: Path, tenant: str) -> dict[str, Any]:
    if path.exists():
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data
    return {"schema_version": "2.0", "tenant": tenant, "documents": [], "facts": []}


def _write(path: Path, raw: dict[str, Any]) -> Corpus:
    try:
        corpus = Corpus.model_validate(raw)
    except ValidationError as exc:
        raise SystemExit(f"corpus would be invalid, nothing written:\n{exc}") from exc
    path.parent.mkdir(parents=True, exist_ok=True)
    body = '{\n  "schema_version": %s,\n  "tenant": %s,\n  "documents": [\n%s\n  ],\n  "facts": [\n%s\n  ]\n}\n' % (
        json.dumps(raw["schema_version"]),
        json.dumps(raw["tenant"]),
        ",\n".join("    " + json.dumps(d, separators=(",", ":")) for d in raw["documents"]),
        ",\n".join("    " + json.dumps(f, separators=(",", ":")) for f in raw["facts"]),
    )
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".corpus-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(body)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    return corpus


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def cmd_validate(args: argparse.Namespace) -> int:
    store = CorpusStore(Path(args.data_dir))
    try:
        count = store.check_all()
    except CorpusError as exc:
        print(f"INVALID: {exc}", file=sys.stderr)
        return 1
    for tenant in store.tenants():
        corpus = store.get(tenant)
        print(f"{tenant}: {len(corpus.documents)} documents, {len(corpus.facts)} facts")
    print(f"OK: {count} tenant corpus file(s) valid")
    return 0


def cmd_schema(args: argparse.Namespace) -> int:
    path = Path(args.path)
    rendered = json.dumps(corpus_json_schema(), indent=2, sort_keys=True) + "\n"
    if args.check:
        if not path.exists() or path.read_text(encoding="utf-8") != rendered:
            print(f"{path} is out of date; run: python -m app.ingest schema {path}", file=sys.stderr)
            return 1
        print(f"{path} is up to date")
        return 0
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(rendered, encoding="utf-8")
    print(f"wrote {path}")
    return 0


def cmd_register(args: argparse.Namespace) -> int:
    path = _corpus_path(Path(args.data_dir), args.tenant)
    raw = _load_raw(path, args.tenant)
    raw["documents"].append(
        {
            "doc_id": args.doc_id,
            "title": args.title,
            "fiscal_year": args.fiscal_year,
            "period_end": args.period_end,
            "filed_at": args.filed_at,
            "revision": args.revision,
            "supersedes": args.supersedes,
            "sha256": sha256_file(Path(args.file)),
            "classification": args.classification,
            "allowed_roles": [r.strip() for r in args.roles.split(",") if r.strip()],
        }
    )
    if not raw["facts"]:
        raise SystemExit("register the document together with at least one fact (use import-facts --register-from)")
    _write(path, raw)
    print(f"registered {args.doc_id} for {args.tenant}")
    return 0


def cmd_import(args: argparse.Namespace) -> int:
    path = _corpus_path(Path(args.data_dir), args.tenant)
    raw = _load_raw(path, args.tenant)
    if args.register_from:
        reg = json.loads(Path(args.register_from).read_text(encoding="utf-8"))
        reg["sha256"] = sha256_file(Path(reg.pop("file")))
        raw["documents"].append(reg)
    with open(args.csv, newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = set(CSV_COLUMNS) - set(reader.fieldnames or ())
        if missing:
            raise SystemExit(f"CSV is missing columns: {sorted(missing)}")
        added = 0
        for row in reader:
            fact: dict[str, Any] = {
                "fact_id": row["fact_id"],
                "doc_id": args.doc_id,
                "fiscal_year": int(row["fiscal_year"]),
                "period_type": "annual",
                "metric": row["metric"],
                "segment": row["segment"] or "consolidated",
                "basis": row["basis"] or "GAAP",
                "page": int(row["page"]),
                "printed_page": row["printed_page"] or None,
                "text": row["text"],
                "extraction": {
                    "method": "table_parser",
                    "extracted_by": args.extracted_by,
                    "reviewed_by": args.reviewed_by,
                    "reviewed_at": args.reviewed_at,
                    "confidence": row["confidence"] or "1",
                },
            }
            if row["value"]:
                fact["value"] = row["value"]
                fact["currency"] = row["currency"]
            raw["facts"].append(fact)
            added += 1
    corpus = _write(path, raw)
    print(f"imported {added} facts; {args.tenant} now has {len(corpus.facts)} facts")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.ingest", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("validate", help="validate every tenant corpus under a data directory")
    p.add_argument("data_dir")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("schema", help="write or check the published JSON Schema")
    p.add_argument("path")
    p.add_argument("--check", action="store_true")
    p.set_defaults(func=cmd_schema)

    p = sub.add_parser("register-document", help="add a source document (hashes the file)")
    for name in ("data-dir", "tenant", "file", "doc-id", "title", "period-end", "filed-at", "classification", "roles"):
        p.add_argument(f"--{name}", required=True)
    p.add_argument("--fiscal-year", type=int, required=True)
    p.add_argument("--revision", type=int, default=1)
    p.add_argument("--supersedes")
    p.set_defaults(func=cmd_register)

    p = sub.add_parser("import-facts", help="import reviewed facts from a CSV table extract")
    for name in ("data-dir", "tenant", "doc-id", "csv", "extracted-by", "reviewed-by"):
        p.add_argument(f"--{name}", required=True)
    p.add_argument("--reviewed-at", default=date.today().isoformat())
    p.add_argument("--register-from", help="JSON document metadata (with a 'file' path) to register in the same write")
    p.set_defaults(func=cmd_import)

    args = parser.parse_args(argv)
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
