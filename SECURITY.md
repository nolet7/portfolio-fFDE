# Security model

## Reporting

Report vulnerabilities privately through GitHub Security Advisories on this repository, not in public issues.

## Controls

| Area | Control |
| --- | --- |
| Authentication | OIDC JWTs verified against the issuer's JWKS. Issuer, audience, `exp`, `iat`, `sub` and tenant claim are required, with 30 s leeway, and only asymmetric algorithms are accepted. Demo tokens exist only for dev/test and are refused when `APP_ENV=prod`. |
| Authorization | Roles come from IdP groups (`analyst`, `controller`). Documents declare `allowed_roles`, and facts inherit them. Administrative endpoints require `controller`. |
| Tenant isolation | Tenant comes only from an issuer-controlled claim. Each tenant's corpus is a separate file, the tenant id is pattern-checked (no traversal), and the file must declare the same tenant. Test tenants never ship in the image. |
| Input handling | Body size limit, question length limits, and validation errors that do not echo input. The engine refuses unknown terms instead of guessing. |
| Output handling | The dashboard renders all values with `textContent`, under a strict CSP (`script-src 'self'`, no inline script). Model output is treated as untrusted and discarded unless it is a short plain question with no figures or links. It is labelled unverified and never changes the answer. |
| Abuse | Per-identity and per-client token-bucket rate limits with `Retry-After`. |
| Transport and headers | HSTS in prod, `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store` on API responses. |
| Logging | Operational logs carry no question or report text. A separate audit trail records who asked what and which facts were cited. |
| Supply chain | Hash-locked dependencies (`pip install --require-hashes`), pip-audit, Bandit, Trivy image scan, SPDX SBOM, Actions pinned by SHA, Dependabot. |
| Runtime | Non-root UID 10001, read-only root filesystem, all capabilities dropped, seccomp `RuntimeDefault`, restricted Pod Security, NetworkPolicy limiting ingress and egress. |
