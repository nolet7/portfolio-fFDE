# Northstar Financial Report Analyzer

Northstar is a fictional mid-size company. Its FP&A analysts reconcile numbers across annual reports and trace management commentary by hand before sharing findings with leadership. This pilot gives analysts a browser workspace that answers questions about reported revenue, operating and net income, margins, segment revenue and management's stated drivers. Every number is calculated from cited, reviewed report facts, and anything the analyzer cannot support is refused or reported as unanswered.

## Demo

| Ask | You get |
| --- | --- |
| Why did revenue grow from FY2024 to FY2025? | **25.00%** growth, both reported values, and management's stated drivers, with three citations |
| What was FY2024 operating margin? | **10.50%**, plus a note that FY2024 operating income was restated in the FY2025 report, citing both figures |
| How did operating margin change from FY2024 to FY2025? | **+1.50 percentage points** |
| What was FY2023 and FY2024 revenue? | A **partial** answer: FY2024 is answered, FY2023 is listed as not disclosed |
| Forecast FY2026 revenue | A refusal with reason `forward_looking` |

Signed in as a **controller**, the margin question also cites the restricted draft board pack. Analysts never see it.

```mermaid
flowchart TD
    U["Finance analyst or controller"] --> P["TLS ingress + authenticating proxy"]
    P --> A["FastAPI /v1 (rate limits, body limits, security headers)"]
    A --> I["OIDC JWT: issuer tenant claim + finance group to role"]
    I --> S["Tenant corpus store (one validated file per tenant)"]
    S --> V["Role entitlement view (document allowed_roles)"]
    V --> E["Deterministic engine: parse, plan, resolve latest filing, Decimal math"]
    E --> C["Answer + per-part status + citations (doc revision, page, SHA-256)"]
    C --> U
    C -.-> M["Optional model follow-up suggestion (sanitized, labelled unverified)"]
    A --> L["JSON operational logs"]
    A --> T["Separate audit trail: who asked what, which facts were cited"]
    G["Ingestion CLI: register document (hash) + import reviewed table facts"] --> S
```

## Quick start

```bash
make demo          # Docker: builds, starts on http://127.0.0.1:8000 and runs the scripted walkthrough
make demo-import   # imports the FY2023 annual report live, then: make demo-walkthrough
```

The demo data and a 10-minute talk track are in [demo/README.md](demo/README.md). For every deployment path (Compose, local Python, a single VM with TLS, Kubernetes with SSO), see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Run locally

Python 3.12 is required.

```bash
python -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.txt -r requirements-dev.txt
cp .env.example .env   # then set DEMO_ANALYST_TOKEN / DEMO_CONTROLLER_TOKEN (16+ characters)
set -a && . ./.env && set +a
uvicorn app.main:create_app --factory --port 8000 --no-access-log
```

Open the [local dashboard](http://localhost:8000) and enter a demo token. Interactive API docs are at `/docs` outside production.

With Docker:

```bash
docker build -t northstar-finance .
docker run --rm --read-only --cap-drop ALL --env-file .env -p 127.0.0.1:8000:8000 northstar-finance
```

The image defaults to `APP_ENV=prod`, which refuses demo authentication, so the `.env` file must set `APP_ENV=dev`.

## API (v1)

| Method and path | Roles | Purpose |
| --- | --- | --- |
| `POST /v1/ask` | analyst, controller | `{"question": "..."}` returns `status` (`answered`, `partial` or `refused`), `answer`, `reason`, `parts[]`, `sources[]`, `request_id` |
| `GET /v1/documents` | analyst, controller | Documents visible to the caller |
| `POST /v1/admin/reload` | controller | Revalidate and reload the caller's tenant corpus |
| `GET /v1/config` | public | Auth mode and version, used by the dashboard |
| `GET /livez`, `GET /readyz` | public | Liveness, and readiness (every corpus validates) |

The published contract is [`docs/openapi.json`](docs/openapi.json). A test fails if the code drifts from it. Every response carries `X-Request-ID` (an incoming value is reused if well formed).

## Quality gates

```bash
ruff check . && ruff format --check . && mypy
bandit -q -c pyproject.toml -r app evaluation.py
pip-audit --strict --require-hashes --disable-pip -r requirements.txt
python -m app.ingest validate data/tenants
python -m app.ingest schema schema/corpus.schema.json --check
coverage run -m unittest discover -s tests -t . && coverage report   # fails under 90%
python -m evaluation                                                   # fails below eval/thresholds.json
```

CI runs all of these, then builds the image, scans it with Trivy, generates an SPDX SBOM, checks that production config refuses demo auth, and smoke-tests a read-only, non-root container. Actions are pinned by commit SHA, and Dependabot keeps pip, Actions and the base image current.

## Data

Evidence lives in `data/tenants/<tenant>/corpus.json`, one file per tenant, validated against [`schema/corpus.schema.json`](schema/corpus.schema.json). Each fact records its currency, fiscal year, segment, accounting basis, source page and printed page, and an extraction record with an independent reviewer. Each document records its revision, filing date, supersession and SHA-256. Restatements, superseded revisions, segment reconciliation and conflicting disclosures are handled explicitly. See [docs/DATA_CONTRACT.md](docs/DATA_CONTRACT.md).

The checked-in corpus is synthetic. Document hashes are SHA-256 digests of placeholder strings, because no real PDFs exist. Cross-tenant test data lives only under `tests/fixtures/` and is not shipped in the image.

## Evaluation

`eval/golden.jsonl` holds 41 cases covering answers, restatements, segments, entitlements, partial answers and every refusal reason. The report gives status accuracy, answer-fact recall, citation precision and recall, refusal precision and recall, and p50/p95 engine latency. This is a regression benchmark on synthetic data, not an estimate of accuracy on real filings. Before a customer go-live, build a held-out set from that customer's own filings, including ambiguous and conflicting disclosures, and measure analyst lookup time before and after deployment.

## Production

Production uses `AUTH_MODE=oidc` with the customer's issuer: tenant from an issuer-controlled claim, role from finance groups, asymmetric algorithms only. Put the service behind TLS and an authenticating proxy (for example oauth2-proxy) that forwards the access token. Kubernetes manifests (restricted pod security, read-only root filesystem, NetworkPolicy, PDB, probes) are in [`deploy/k8s`](deploy/k8s). Operations, alerting and incident procedures are in [docs/RUNBOOK.md](docs/RUNBOOK.md), and the security model is in [SECURITY.md](SECURITY.md).

## Known limits

- The rate limiter is per process. With several replicas, enforce limits at the gateway or swap in a shared store.
- PDF text and table extraction happen upstream. The ingestion CLI accepts reviewed CSV table extracts and hashes the source PDF, but does not parse PDFs itself.
- Question understanding is deterministic and deliberately strict: unknown terms are refused rather than guessed. Broader language coverage should be added from measured analyst questions, with golden cases for each addition.
