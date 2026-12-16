import hmac
import os
from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True)
class Actor:
    subject: str
    tenant: str
    role: str


@lru_cache
def jwks(url):
    return jwt.PyJWKClient(url, timeout=3)


def identity(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    if credentials is None:
        raise HTTPException(401, "Bearer authentication required")
    token = credentials.credentials
    if os.getenv("AUTH_MODE") == "demo":
        for name, role, tenant in (
            ("DEMO_HANDLER_TOKEN", "handler", "northstar"),
            ("DEMO_APPROVER_TOKEN", "approver", "northstar"),
            ("DEMO_OTHER_TOKEN", "approver", "other"),
        ):
            expected = os.getenv(name)
            if expected and hmac.compare_digest(token, expected):
                return Actor(f"demo-{name.lower()}", tenant, role)
    elif os.getenv("OIDC_JWKS_URL"):
        try:
            decoded = jwt.decode(
                token, jwks(os.environ["OIDC_JWKS_URL"]).get_signing_key_from_jwt(token).key,
                algorithms=["RS256"], issuer=os.environ["OIDC_ISSUER"],
                audience=os.environ["OIDC_AUDIENCE"], options={"require": ["exp", "sub", "tenant"]},
            )
            groups = decoded.get("groups", [])
            if not isinstance(groups, list):
                raise ValueError("Invalid groups")
            role = "approver" if os.getenv("OIDC_APPROVER_GROUP", "finance-admin") in groups else "handler"
            if role == "handler" and os.getenv("OIDC_HANDLER_GROUP", "finance-analyst") not in groups:
                raise HTTPException(403, "Finance membership required")
            if isinstance(decoded["tenant"], str) and decoded["tenant"]:
                return Actor(decoded["sub"], decoded["tenant"], role)
        except (jwt.PyJWTError, ValueError, KeyError):
            pass
    raise HTTPException(401, "Invalid credentials")
