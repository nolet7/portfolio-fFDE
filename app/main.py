import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import httpx
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse
from pydantic import BaseModel, Field, ValidationError

from app.auth import Actor, identity
from app.domain import DATA, Claim, Identifier, assess, explain
from app.integrations import CustomerSystems
from app.storage import audit, connection, initialize

systems = CustomerSystems(os.getenv("CUSTOMER_CLAIMS_URL", "http://localhost:8001"),
                          os.getenv("CUSTOMER_PAYMENTS_URL", "http://localhost:8001"))
policies = json.loads((DATA / "policies.json").read_text())


@asynccontextmanager
async def lifespan(_app):
    initialize()
    yield


app = FastAPI(lifespan=lifespan)


@app.middleware("http")
async def correlation(request, call_next):
    request.state.correlation = uuid4().hex
    response = await call_next(request)
    response.headers["X-Request-ID"] = request.state.correlation
    return response


@app.get("/")
def dashboard():
    return FileResponse(Path(__file__).with_name("dashboard.html"))


@app.get("/health")
def health():
    with connection() as db:
        db.execute("SELECT COUNT(*) FROM claims")
    try:
        for endpoint in {systems.claims_url, systems.payments_url}:
            httpx.get(f"{endpoint}/health", timeout=2).raise_for_status()
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Customer connector unavailable") from exc
    return {"status": "ready"}


def find(db, actor, claim_id):
    result = db.execute("SELECT * FROM claims WHERE tenant=? AND id=?", (actor.tenant, claim_id)).fetchone()
    if result is None:
        raise HTTPException(404, "Claim not found")
    return result


def view(row):
    return dict(row) | {"result": json.loads(row["result"])}


@app.post("/claims/{claim_id}/assess")
def assessment(claim_id: Identifier, request: Request, actor: Actor = Depends(identity)):
    with connection() as db:
        current = db.execute("SELECT * FROM claims WHERE tenant=? AND id=?", (actor.tenant, claim_id)).fetchone()
    if current and current["state"] != "sent_back":
        return view(current)
    try:
        claim = Claim.model_validate(systems.claim(actor.tenant, claim_id))
    except httpx.HTTPStatusError as exc:
        raise HTTPException(404 if exc.response.status_code == 404 else 502, "Claims source refused the request") from exc
    except (httpx.HTTPError, ValidationError, ValueError) as exc:
        raise HTTPException(502, "Claims source unavailable or invalid") from exc
    if (claim.tenant, claim.id) != (actor.tenant, claim_id):
        raise HTTPException(502, "Claims source returned a mismatched record")
    result = assess(claim, policies)
    try:
        result["explanation"] = explain(result, os.getenv("OLLAMA_URL"), os.getenv("OLLAMA_MODEL", "llama3.2"))
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        result["explanation"] = result["reason"]
    with connection(write=True) as db:
        if current:
            changed = db.execute(
                "UPDATE claims SET state=?, result=?, revision=revision+1 WHERE tenant=? AND id=? AND state='sent_back' AND revision=?",
                (result["state"], json.dumps(result), actor.tenant, claim_id, current["revision"]),
            )
        else:
            changed = db.execute(
                "INSERT OR IGNORE INTO claims(tenant,id,state,result) VALUES (?,?,?,?)",
                (actor.tenant, claim_id, result["state"], json.dumps(result)),
            )
        if changed.rowcount:
            audit(db, actor.tenant, claim_id, actor.subject, "assessed", request.state.correlation)
        return view(find(db, actor, claim_id))


@app.get("/claims/{claim_id}")
def detail(claim_id: Identifier, actor: Actor = Depends(identity)):
    with connection() as db:
        row = view(find(db, actor, claim_id))
        audit_rows = db.execute("SELECT event,actor,at,correlation FROM audit WHERE tenant=? AND claim_id=? ORDER BY id",
                                (actor.tenant, claim_id))
        return row | {"audit": [dict(item) for item in audit_rows]}


class Review(BaseModel):
    revision: int = Field(gt=0, strict=True)
    note: str = Field(default="", max_length=1000)


@app.post("/claims/{claim_id}/{action}")
def review(claim_id: Identifier, action: str, body: Review, request: Request, actor: Actor = Depends(identity)):
    if action not in {"approve", "send_back"}:
        raise HTTPException(404, "Unknown action")
    if actor.role != "approver":
        raise HTTPException(403, "Approver role required")
    if action == "send_back" and not body.note.strip():
        raise HTTPException(422, "Review note required")
    with connection(write=True) as db:
        row = find(db, actor, claim_id)
        if action == "approve" and row["revision"] == body.revision and row["state"] in {"queued", "paid", "manual"}:
            return view(row)
        if row["state"] != "review" or row["revision"] != body.revision:
            raise HTTPException(409, "Claim changed. Reload before reviewing.")
        if action == "approve" and os.getenv("PAYOUT_MODE", "shadow") != "sandbox":
            raise HTTPException(409, "Shadow mode blocks payment writes")
        state = "queued" if action == "approve" else "sent_back"
        if action == "approve":
            key = uuid4().hex
            db.execute("INSERT INTO outbox(key,tenant,claim_id,cents) VALUES (?,?,?,?)",
                       (key, actor.tenant, claim_id, json.loads(row["result"])["cents"]))
            audit(db, actor.tenant, claim_id, actor.subject, "payment_enqueued", key)
        db.execute("UPDATE claims SET state=?,note=? WHERE tenant=? AND id=?",
                   (state, body.note.strip(), actor.tenant, claim_id))
        audit(db, actor.tenant, claim_id, actor.subject, action, request.state.correlation)
        return view(find(db, actor, claim_id))


def counts(tenant=None):
    where, args = (" WHERE tenant=?", (tenant,)) if tenant is not None else ("", ())
    with connection() as db:
        claims = db.execute(f"SELECT state,COUNT(*) AS count FROM claims{where} GROUP BY state", args)
        payments = db.execute(f"SELECT state,COUNT(*) AS count,SUM(attempts) AS attempts FROM outbox{where} GROUP BY state", args)
        return {"claims": [dict(row) for row in claims], "payments": [dict(row) for row in payments]}


@app.get("/ops")
def operations(actor: Actor = Depends(identity)):
    return counts(actor.tenant)


@app.get("/metrics", response_class=PlainTextResponse, include_in_schema=False)
def metrics(actor: Actor = Depends(identity)):
    snapshot = counts(actor.tenant)
    lines = [f'claims_current{{state="{row["state"]}"}} {row["count"]}' for row in snapshot["claims"]]
    lines.extend(f'payment_attempts_total{{state="{row["state"]}"}} {row["attempts"]}' for row in snapshot["payments"])
    return "\n".join(lines) + "\n"
