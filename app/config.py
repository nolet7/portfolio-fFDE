"""Typed, validated runtime configuration. Invalid configuration stops startup."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

DEFAULT_DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "tenants"
MIN_DEMO_TOKEN_LENGTH = 16
ALLOWED_JWT_ALGORITHMS = frozenset({"RS256", "RS384", "RS512", "PS256", "ES256", "ES384"})


class ConfigError(ValueError):
    pass


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name, "")
    try:
        return int(raw) if raw else default
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc


def _float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name, "")
    try:
        return float(raw) if raw else default
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number") from exc


@dataclass(frozen=True)
class Settings:
    env: str = "dev"
    auth_mode: str = "demo"
    data_dir: Path = DEFAULT_DATA_DIR
    demo_tokens: Mapping[str, tuple[str, str]] = field(default_factory=dict)  # token -> (role, tenant)
    oidc_jwks_url: str | None = None
    oidc_issuer: str | None = None
    oidc_audience: str | None = None
    oidc_algorithms: tuple[str, ...] = ("RS256",)
    oidc_tenant_claim: str = "tenant"
    oidc_groups_claim: str = "groups"
    oidc_analyst_group: str = "finance-analyst"
    oidc_controller_group: str = "finance-controller"
    rate_limit_per_minute: int = 30
    max_body_bytes: int = 8192
    ollama_url: str | None = None
    ollama_model: str = "llama3.2"
    ollama_api_key: str | None = None
    ollama_timeout_seconds: float = 2.5
    audit_log_path: Path | None = None
    audit_include_question: bool = True
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if env is None else env
        demo_tokens: dict[str, tuple[str, str]] = {}
        for var, role, tenant in (
            ("DEMO_ANALYST_TOKEN", "analyst", "northstar"),
            ("DEMO_CONTROLLER_TOKEN", "controller", "northstar"),
            ("DEMO_OTHER_TOKEN", "analyst", "other"),
        ):
            if env.get(var):
                demo_tokens[env[var]] = (role, tenant)
        audit_path = env.get("AUDIT_LOG_PATH")
        settings = cls(
            env=env.get("APP_ENV", "prod"),
            auth_mode=env.get("AUTH_MODE", ""),
            data_dir=Path(env.get("DATA_DIR") or DEFAULT_DATA_DIR),
            demo_tokens=demo_tokens,
            oidc_jwks_url=env.get("OIDC_JWKS_URL") or None,
            oidc_issuer=env.get("OIDC_ISSUER") or None,
            oidc_audience=env.get("OIDC_AUDIENCE") or None,
            oidc_algorithms=tuple(a.strip() for a in env.get("OIDC_ALGORITHMS", "RS256").split(",") if a.strip()),
            oidc_tenant_claim=env.get("OIDC_TENANT_CLAIM", "tenant"),
            oidc_groups_claim=env.get("OIDC_GROUPS_CLAIM", "groups"),
            oidc_analyst_group=env.get("OIDC_ANALYST_GROUP", "finance-analyst"),
            oidc_controller_group=env.get("OIDC_CONTROLLER_GROUP", "finance-controller"),
            rate_limit_per_minute=_int(env, "RATE_LIMIT_PER_MINUTE", 30),
            max_body_bytes=_int(env, "MAX_BODY_BYTES", 8192),
            ollama_url=(env.get("OLLAMA_URL") or "").rstrip("/") or None,
            ollama_model=env.get("OLLAMA_MODEL", "llama3.2"),
            ollama_api_key=env.get("OLLAMA_API_KEY") or None,
            ollama_timeout_seconds=_float(env, "OLLAMA_TIMEOUT_SECONDS", 2.5),
            audit_log_path=Path(audit_path) if audit_path else None,
            audit_include_question=_bool(env.get("AUDIT_INCLUDE_QUESTION"), True),
            log_level=env.get("LOG_LEVEL", "INFO").upper(),
        )
        settings.validate()
        return settings

    def validate(self) -> None:
        errors: list[str] = []
        if self.env not in {"dev", "test", "prod"}:
            errors.append("APP_ENV must be dev, test or prod")
        if self.auth_mode not in {"demo", "oidc"}:
            errors.append("AUTH_MODE must be set to demo or oidc")
        if self.auth_mode == "demo":
            if self.env == "prod":
                errors.append("AUTH_MODE=demo is not allowed when APP_ENV=prod")
            if not self.demo_tokens:
                errors.append("AUTH_MODE=demo requires at least one DEMO_*_TOKEN")
            if any(len(t) < MIN_DEMO_TOKEN_LENGTH for t in self.demo_tokens):
                errors.append(f"demo tokens must be at least {MIN_DEMO_TOKEN_LENGTH} characters")
        if self.auth_mode == "oidc":
            for name, value in (
                ("OIDC_JWKS_URL", self.oidc_jwks_url),
                ("OIDC_ISSUER", self.oidc_issuer),
                ("OIDC_AUDIENCE", self.oidc_audience),
            ):
                if not value:
                    errors.append(f"{name} is required when AUTH_MODE=oidc")
            if self.oidc_jwks_url and urlparse(self.oidc_jwks_url).scheme != "https":
                errors.append("OIDC_JWKS_URL must use https")
            bad = set(self.oidc_algorithms) - ALLOWED_JWT_ALGORITHMS
            if bad or not self.oidc_algorithms:
                errors.append(f"OIDC_ALGORITHMS must be asymmetric algorithms from {sorted(ALLOWED_JWT_ALGORITHMS)}")
        if self.ollama_url:
            parsed = urlparse(self.ollama_url)
            local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                errors.append("OLLAMA_URL must be an http(s) URL")
            elif self.env == "prod" and parsed.scheme != "https" and not local:
                errors.append("OLLAMA_URL must use https in prod unless it is a loopback sidecar")
        if not 1 <= self.rate_limit_per_minute <= 10_000:
            errors.append("RATE_LIMIT_PER_MINUTE must be between 1 and 10000")
        if not 1024 <= self.max_body_bytes <= 1_048_576:
            errors.append("MAX_BODY_BYTES must be between 1024 and 1048576")
        if not 0.1 <= self.ollama_timeout_seconds <= 30:
            errors.append("OLLAMA_TIMEOUT_SECONDS must be between 0.1 and 30")
        if self.log_level not in {"DEBUG", "INFO", "WARNING", "ERROR"}:
            errors.append("LOG_LEVEL must be DEBUG, INFO, WARNING or ERROR")
        if errors:
            raise ConfigError("; ".join(errors))
