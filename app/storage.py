import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DB = Path(os.getenv("CLAIMS_DB", "var/claims.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS claims (
    tenant TEXT, id TEXT, state TEXT NOT NULL, result TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '', revision INTEGER NOT NULL DEFAULT 1,
    PRIMARY KEY(tenant,id)
);
CREATE TABLE IF NOT EXISTS outbox (
    key TEXT PRIMARY KEY, tenant TEXT NOT NULL, claim_id TEXT NOT NULL,
    cents INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0, next_at REAL NOT NULL DEFAULT 0,
    lease TEXT, receipt TEXT
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, tenant TEXT NOT NULL, claim_id TEXT NOT NULL,
    actor TEXT NOT NULL, event TEXT NOT NULL, correlation TEXT NOT NULL,
    at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


@contextmanager
def connection(path=DB, write=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        if write:
            db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def initialize():
    with connection() as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)


def audit(db, tenant, claim_id, actor, event, correlation):
    db.execute(
        "INSERT INTO audit(tenant,claim_id,actor,event,correlation) VALUES(?,?,?,?,?)",
        (tenant, claim_id, actor, event, correlation),
    )


if __name__ == "__main__":
    initialize()
