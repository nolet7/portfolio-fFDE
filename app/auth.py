"""Authentication (demo tokens or OIDC JWTs) and role-based authorization."""

from __future__ import annotations

import hmac
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings
from app.schema import TENANT_RE, Role

bearer = HTTPBearer(auto_error=False)
UNAUTHORIZED = {"WWW-Authenticate": "Bearer"}


@dataclass(frozen=True)
class Actor:
    subject: str
    tenant: str
    role: Role


@lru_cache(maxsize=8)
def jwks_client(url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=600, timeout=3)


def _demo(token: str, settings: Settings) -> Actor | None:
    match: Actor | None = None
    # Compare against every token so timing does not reveal which one matched.
    for expected, (role, tenant) in settings.demo_tokens.items():
        if hmac.compare_digest(token.encode(), expected.encode()):
            match = Actor(f"demo-{role}-{tenant}", tenant, Role(role))
    return match


def _oidc(token: str, settings: Settings) -> Actor:
    if not (settings.oidc_jwks_url and settings.oidc_issuer and settings.oidc_audience):
        raise HTTPException(503, "Identity provider is not configured")
    try:
        key = jwks_client(settings.oidc_jwks_url).get_signing_key_from_jwt(token).key
        claims = jwt.decode(
            token,
            key,
            algorithms=list(settings.oidc_algorithms),
            issuer=settings.oidc_issuer,
            audience=settings.oidc_audience,
            leeway=30,
            options={"require": ["exp", "iat", "sub", "iss", "aud", settings.oidc_tenant_claim]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(401, "Invalid credentials", headers=UNAUTHORIZED) from exc
    tenant = claims.get(settings.oidc_tenant_claim)
    subject = claims.get("sub")
    groups = claims.get(settings.oidc_groups_claim, [])
    if not isinstance(tenant, str) or not TENANT_RE.fullmatch(tenant):
        raise HTTPException(401, "Invalid credentials", headers=UNAUTHORIZED)
    if not isinstance(subject, str) or not subject:
        raise HTTPException(401, "Invalid credentials", headers=UNAUTHORIZED)
    if not isinstance(groups, list) or not all(isinstance(g, str) for g in groups):
        raise HTTPException(401, "Invalid credentials", headers=UNAUTHORIZED)
    if settings.oidc_controller_group in groups:
        role = Role.CONTROLLER
    elif settings.oidc_analyst_group in groups:
        role = Role.ANALYST
    else:
        raise HTTPException(403, "Finance group membership required")
    return Actor(subject, tenant, role)


def identity(request: Request, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)) -> Actor:
    settings: Settings = request.app.state.settings
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(401, "Bearer authentication required", headers=UNAUTHORIZED)
    token = credentials.credentials
    if len(token) > 8192:
        raise HTTPException(401, "Invalid credentials", headers=UNAUTHORIZED)
    if settings.auth_mode == "demo":
        actor = _demo(token, settings)
        if actor is None:
            raise HTTPException(401, "Invalid credentials", headers=UNAUTHORIZED)
    else:
        actor = _oidc(token, settings)
    request.state.actor = actor
    return actor


def require(*roles: Role) -> Callable[..., Actor]:
    allowed = frozenset(roles)

    def dependency(actor: Actor = Depends(identity)) -> Actor:
        if actor.role not in allowed:
            raise HTTPException(403, "Insufficient role for this operation")
        return actor

    return dependency
