# Runbook: Northstar Financial Report Analyzer

## Service overview

Stateless FastAPI service (`uvicorn app.main:create_app --factory`). It reads tenant corpora from a read-only `DATA_DIR`, verifies OIDC JWTs against the customer issuer's JWKS, and optionally calls a model endpoint for follow-up suggestions. The answer path has no other dependencies.

## Configuration

All settings are environment variables and are validated at startup. Invalid configuration exits the process with a message naming every problem. See `.env.example` for the full list. Key rules:

- `APP_ENV=prod` requires `AUTH_MODE=oidc`. Demo tokens are refused.
- `OIDC_JWKS_URL` must be https, and `OIDC_ALGORITHMS` must be asymmetric.
- In prod, `OLLAMA_URL` must be https unless it is a loopback sidecar.
- Startup fails if any tenant corpus is invalid, so a bad data release never takes traffic.

## Service level objectives

| SLI | Objective (30-day window) | Source |
| --- | --- | --- |
| Availability: non-5xx share of `/v1/ask` responses | 99.5% | `http_request` logs (`status`) |
| Latency: p95 of `duration_ms` for `/v1/ask` | < 500 ms with the model disabled, < 3 s with it enabled | `http_request` logs |
| Correctness: golden-set evaluation | 100% on every release | CI `eval-report.json` |

## Alerts

| Condition | Severity | First action |
| --- | --- | --- |
| `/readyz` failing on all pods for 2 min | Page | See "Corpus invalid or unavailable" |
| 5xx rate > 1% for 10 min | Page | Check `unhandled_error` and `corpus_unavailable` logs by `request_id` |
| 401 rate > 20% for 10 min | Ticket | Likely an IdP key rotation or audience change; check JWKS reachability |
| 429 rate > 5% for 15 min | Ticket | Review `RATE_LIMIT_PER_MINUTE` against real usage, or look for an abusive client |
| `model_suggestion_unavailable` > 50% for 30 min | Ticket | The model endpoint is degraded. Answers are unaffected. |

## Logs

- **Operational** (stdout, JSON): `http_request`, `financial_query` (outcome, reason, citation count), `startup`, `corpus_unavailable`, `readiness_failed`, `model_suggestion_*`. These contain no question text and no report text.
- **Audit** (`northstar.audit`, to `AUDIT_LOG_PATH` or stdout): `financial_query` with subject, tenant, role, question (unless `AUDIT_INCLUDE_QUESTION=false`), question SHA-256, outcome, cited fact and document ids. Also `corpus_reloaded` and `corpus_reload_failed`. Ship these to an access-controlled, retention-managed store (for example WORM storage for 7 years if finance record-keeping rules apply).

Correlate any user report with the `Request ...` id shown in the dashboard, which is also in the `X-Request-ID` header.

## Incidents

### Corpus invalid or unavailable

1. `kubectl logs` and look for `corpus_unavailable` or `readiness_failed`. The error names the tenant and the validation failure.
2. Run `python -m app.ingest validate <data dir>` against the mounted data to reproduce.
3. Roll the data volume back to the last good release, or fix the data through a PR. Pods become ready again on their own because the store reloads on file change.

### Identity provider outage or key rotation

JWKS keys are cached for 10 minutes. A new signing key is fetched automatically when an unknown `kid` arrives. If the IdP is down and the cache has expired, requests fail with 401. Nothing is cached beyond the IdP's keys, so there is no workaround that bypasses verification. Communicate the outage instead.

### Suspected cross-tenant exposure

1. Pull the audit records for the affected `request_id`s. `tenant` and `doc_ids` show exactly what was served.
2. Corpora are separate files per tenant, and documents carry `allowed_roles`. Check the token claims (`tenant`, groups) that the IdP issued.
3. Rotate any affected credentials and notify the security owner within the agreed SLA.

### Rotate demo tokens (non-production only)

Update `DEMO_*_TOKEN` and restart. Tokens must be 16+ characters. Demo mode cannot run with `APP_ENV=prod`.

## Releases

1. Merge to `main` only through a PR with green CI (lint, types, security scans, tests at 90%+ coverage, evaluation, image scan, smoke test).
2. Build and push the image, then pin it by digest in `deploy/k8s/kustomization.yaml`.
3. `kubectl apply -k deploy/k8s`. Rolling updates use `maxUnavailable: 0`, and the startup probe gates traffic on corpus validation.
4. Roll back with `kubectl rollout undo deployment/northstar-finance -n northstar-finance`.
