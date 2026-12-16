from datetime import date
from pathlib import Path
from typing import Annotated

import httpx
from pydantic import BaseModel, StringConstraints, Field

DATA = Path(__file__).resolve().parents[1] / "data"
Identifier = Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


class Claim(BaseModel):
    id: Identifier
    tenant: Identifier
    incident_date: date
    delay_hours: int = Field(ge=0, le=720, strict=True)
    expense_cents: int = Field(ge=0, le=10_000_000, strict=True)
    evidence_verified: bool = Field(strict=True)


def assess(claim, policies):
    matches = [
        policy for policy in policies
        if policy["tenant"] == claim.tenant
        and policy["effective"] <= claim.incident_date.isoformat() < policy["expires"]
    ]
    if len(matches) != 1:
        return {"state": "referred", "cents": 0, "reason": "Policy is missing or ambiguous"}
    policy = matches[0]
    result = {"citation": f'{policy["version"]} §{policy["section"]}', "excerpt": policy["text"]}
    if not claim.evidence_verified:
        return result | {"state": "referred", "cents": 0, "reason": "Verify delay and receipts"}
    cents = min(claim.expense_cents, policy["cap_cents"]) if claim.delay_hours >= policy["min_hours"] else 0
    return result | {
        "state": "review" if cents else "ineligible",
        "cents": cents,
        "reason": "Verified evidence meets policy" if cents else "No reimbursable expense under policy",
    }


def explain(result, model_url, model):
    if not model_url:
        return result["reason"]
    response = httpx.post(
        f"{model_url}/api/chat",
        json={"model": model, "stream": False, "messages": [
            {"role": "system", "content": "Summarize the supplied decision and evidence in one sentence. Do not change the decision or amount."},
            {"role": "user", "content": str(result)},
        ]},
        timeout=8,
    )
    response.raise_for_status()
    return response.json()["message"]["content"][:1000]
