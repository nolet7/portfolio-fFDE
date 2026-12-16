import json
import os
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from app.domain import DATA, Identifier
from app.storage import connection

app = FastAPI()
DB = Path(os.getenv("PAYMENTS_DB", "var/payments.db"))


class Payment(BaseModel):
    tenant: Identifier
    claim_id: Identifier
    cents: int = Field(gt=0, strict=True)


@app.get("/health")
def health():
    with connection(DB) as db:
        db.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/claims/{tenant}/{claim_id}")
def claim(tenant: Identifier, claim_id: Identifier):
    for item in json.loads((DATA / "claims.json").read_text()):
        if (item["tenant"], item["id"]) == (tenant, claim_id):
            return item
    raise HTTPException(404, "Claim not found")


@app.put("/payments/{key}")
def pay(key: str, payment: Payment):
    body = payment.model_dump_json()
    with connection(DB, write=True) as db:
        db.execute("CREATE TABLE IF NOT EXISTS payments (key TEXT PRIMARY KEY, body TEXT NOT NULL)")
        previous = db.execute("SELECT body FROM payments WHERE key=?", (key,)).fetchone()
        if previous and previous["body"] != body:
            raise HTTPException(409, "Payment key already used with different parameters")
        if not previous:
            db.execute("INSERT INTO payments VALUES (?,?)", (key, body))
    if not previous and payment.claim_id == os.getenv("MOCK_TIMEOUT_CLAIM"):
        time.sleep(4)
    return {"receipt": f"mock-{key}"}
