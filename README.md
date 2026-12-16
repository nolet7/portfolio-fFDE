# Atlas Travel Claims | Enterprise FDE Capstone

Atlas Travel Insurance is a fictional customer whose handlers spend time finding the right policy wording before approving reimbursement. This case study follows the customer from discovery through a reproducible shadow-mode deployment and a sandbox payment pilot.

## What the pilot delivers

- Versioned, tenant-scoped policy retrieval with cited evidence and deterministic payout calculations.
- Optional Ollama explanation generation. The demo runs with a rule-based explanation when Ollama is unavailable. Model text never drives payment or approval.
- HTTP adapters for a customer claims system and a payment processor, with synthetic provider endpoints.
- Tenant-scoped claims and queue visibility, signed OIDC token validation for configured deployments, and an approver role for moving funds in the sandbox.
- Audit records, request IDs, a transactional payment outbox, leased jobs, retries and provider idempotency.
- A claims dashboard, operational metrics, replay evaluation and a simulated ROI estimate.

[Customer discovery](docs/discovery.md) · [Operations runbook](docs/runbook.md)

## Architecture

```mermaid
flowchart TD
  H["Claims handler or approver"] --> D["Claims dashboard"]
  D --> A["FastAPI and OIDC validation"]
  A --> C["Customer claims API"]
  A --> R["Versioned policy retrieval and payout rules"]
  R --> M["Optional Ollama explanation"]
  A --> S["Claims, audit and outbox storage"]
  S --> W["Leased payment worker"]
  W --> P["Sandbox payment API"]
  A --> T["Readiness and tenant metrics"]
```

## Run the case study

With Docker Compose, copy `.env.example` to `.env` and set distinct synthetic handler and approver tokens. Leave `PAYOUT_MODE=shadow` for a review-only run, or set it to `sandbox` for the payment demonstration.

```bash
docker compose up --build -d
```

Open [the local dashboard](http://localhost:8000) and enter the demo handler token. Assess `CLM-1002` to see the second-half policy and $125 recommendation. Assess `CLM-1003` to see an evidence referral. For the payment demo, switch to the approver token, reload `CLM-1002`, and confirm the payout. The sandbox intentionally delays the first response after recording the payment. Refresh the claim to see the retry and completed payout in the audit. Open **View metrics** to see tenant-scoped claim counts and payment attempts.

To run without Docker, install `requirements.txt` in a Python 3.12 environment, export `AUTH_MODE=demo` and the demo tokens, and start these processes from the repository root in separate terminals:

```bash
uvicorn app.mock:app --port 8001 --no-access-log
uvicorn app.main:app --port 8000 --no-access-log
python -m app.worker
```

For the native timeout demo, set `MOCK_TIMEOUT_CLAIM=CLM-1002` on the mock process and `PAYOUT_MODE=sandbox` on the API process. In a native run, set `OLLAMA_URL` and optionally `OLLAMA_MODEL` on the API process to enable generated explanations.

```bash
python -m unittest discover -s tests -v
python -m evaluation.replay
python -m evaluation.smoke
```

The smoke script reads exported demo tokens. Use `--sandbox` only with a fresh synthetic sandbox to exercise payment explicitly.

## Metrics and business case

| Metric | Result |
|---|---|
| Decision and amount agreement | 4 of 4 labeled synthetic claims in the deterministic replay |
| Cases packaged for review | 2 of 4 synthetic claims |
| Evidence referrals | 1 of 4 synthetic claims |
| Cycle-time reduction | 58.3% in the scenario assuming 12 minutes manually and 5 minutes with assistance |
| Gross annual staff capacity | 700 hours, or $31,500 at $45 per hour and 6,000 annual cases |

The labor figures are assumptions, before software and operations costs. A customer pilot should time equivalent queues and use operational costs to calculate net ROI. Four cases verify the fixture behavior and provide a starting point for a larger held-out evaluation.

## Security and production handoff

Compose binds the console to localhost and uses synthetic bearer credentials. For federated validation, configure `OIDC_JWKS_URL`, `OIDC_ISSUER`, `OIDC_AUDIENCE`, an issuer-controlled `tenant` claim, and group mappings with `OIDC_APPROVER_GROUP` and `OIDC_HANDLER_GROUP`. Put the service behind TLS, configure a customer IdP and token acquisition flow, and validate mappings before real use.

SQLite with WAL supports this single-host deployment. Production rollout requires managed PostgreSQL and migrations, durable centralized audit retention, customer-approved policy ingestion and evidence access, end-to-end OIDC verification, formal SLOs, provider reconciliation and a larger model evaluation set. The sample accepts verified evidence from the source API and keeps the optional model outside the transactional workflow.

The implementation is an original case study informed by [UnderCover](https://github.com/ed-donner/undercover) and the Project 100 capstone brief.
