# Northstar Financial Report Analyzer

Northstar is a fictional mid-size company. Its FP&A analysts reconcile numbers across annual reports and manually trace management commentary before sharing findings with leadership. This FDE pilot gives analysts a browser workspace for questions about reported revenue, growth drivers, and operating margin. Answers include source excerpts and page references.

## Demo

Ask **Why did revenue grow from FY2024 to FY2025?** The sample shows **25.00%** growth, the two reported revenue values, and management's stated drivers. Ask **What was FY2025 operating margin?** to see **12.00%** calculated from operating income and revenue. Ask **Forecast FY2026 revenue** to exercise the refusal path.

```mermaid
flowchart TD
    U["Finance analyst"] --> A["Browser UI and FastAPI"]
    A --> I["Bearer identity and tenant scope"]
    I --> R["Year-filtered lexical retrieval"]
    D["Synthetic report excerpts and table facts"] --> R
    R --> C["Decimal calculations and citation assembly"]
    C --> U
    C --> M["Optional Ollama follow-up suggestion"]
    A --> T["Readiness and correlated outcome logs"]
```

## Run locally

Install `requirements.txt` with Python 3.12. Copy `.env.example` to `.env` and set a local demo token in `DEMO_HANDLER_TOKEN`. Load the environment into your shell or run:

```bash
docker build -t northstar-finance .
docker run --rm --env-file .env -p 127.0.0.1:8000:8000 northstar-finance
```

For a native run, export the same variables and start `uvicorn app.main:app --port 8000 --no-access-log`. Open the [local dashboard](http://localhost:8000) and enter the demo token. `POST /ask` accepts a JSON object with a `question` string and a bearer token. `GET /health` checks that the report corpus can be loaded.

```bash
python -m unittest discover -s tests -v
python -m evaluation
```

## Customer pilot and operating boundaries

Start with a read-only FP&A pilot. The analyst lead validates annual-report values and explanatory evidence. The security owner validates report access through the customer's issuer and tests cross-tenant isolation. Measure report lookup time on the same tasks before and after deployment, alongside citation accuracy and refusal quality.

The checked-in corpus contains pre-extracted synthetic evidence with deterministic source IDs. The default path uses lexical retrieval, supported question patterns, and deterministic calculations. Set `OLLAMA_URL` to enable an optional model-generated follow-up suggestion in the API response. The answer and citations are produced independently of that suggestion, so a model timeout still returns the report-backed answer.

Configure `OIDC_JWKS_URL`, `OIDC_ISSUER`, `OIDC_AUDIENCE`, and the finance group mappings for federated verification. Use an issuer-controlled tenant claim and a customer-managed token acquisition flow. Outcome logs include request IDs without question or report text.

## Evaluation and production handoff

The golden replay measures Recall@5, fact matches, exact citation sets, correct refusals, and engine latency on six synthetic questions. It does not estimate production accuracy or business savings. For a customer deployment, add PDF and table ingestion with document revision tracking, a persistent hybrid index with document-level entitlements, customer identity integration tests, and a held-out evaluation with ambiguous, conflicting, and missing disclosures. Use richer semantic retrieval only after measuring the baseline.
