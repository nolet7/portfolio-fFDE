import os
import time
from uuid import uuid4

import httpx

from app.integrations import CustomerSystems
from app.storage import audit, connection, initialize


def process_one(systems):
    now = time.time()
    lease = uuid4().hex
    with connection(write=True) as db:
        job = db.execute(
            "SELECT * FROM outbox WHERE state IN ('pending','processing') AND next_at<=? ORDER BY next_at LIMIT 1",
            (now,),
        ).fetchone()
        if job is None:
            return False
        db.execute(
            "UPDATE outbox SET state='processing', lease=?, next_at=? WHERE key=?",
            (lease, now + 30, job["key"]),
        )
    tenant, claim_id, key = job["tenant"], job["claim_id"], job["key"]
    attempts = job["attempts"] + 1
    try:
        receipt = systems.payment(key, {"tenant": tenant, "claim_id": claim_id, "cents": job["cents"]})["receipt"]
        state = "paid"
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        permanent = isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in {400, 401, 403, 404, 409, 422}
        state = "manual" if permanent or attempts >= 5 else "pending"
        receipt = None
    with connection(write=True) as db:
        updated = db.execute(
            "UPDATE outbox SET state=?,attempts=?,receipt=?,next_at=?,lease=NULL WHERE key=? AND lease=?",
            (state, attempts, receipt, time.time() + min(60, 2**attempts), key, lease),
        )
        if updated.rowcount:
            if state in {"paid", "manual"}:
                db.execute("UPDATE claims SET state=? WHERE tenant=? AND id=?", (state, tenant, claim_id))
            audit(db, tenant, claim_id, "payments-worker", f"payment_{state}", key)
    return True


if __name__ == "__main__":
    initialize()
    customers = CustomerSystems(os.getenv("CUSTOMER_CLAIMS_URL", "http://localhost:8001"),
                                os.getenv("CUSTOMER_PAYMENTS_URL", "http://localhost:8001"))
    while True:
        if not process_one(customers):
            time.sleep(1)
