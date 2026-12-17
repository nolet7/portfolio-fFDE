# Demo kit

Everything here is synthetic. Northstar is a fictional company.

| File | What it is |
| --- | --- |
| `../data/tenants/northstar/corpus.json` | The shipped corpus: FY2024 and FY2025 annual reports, plus a restricted FY2025 draft board pack (14 facts) |
| `fy2023/northstar-fy2023-annual-report.pdf` | A 4-page FY2023 annual report used to demonstrate ingestion |
| `fy2023/facts.csv` | Reviewed table extract of that report (7 facts: revenue, segments, operating and net income, drivers) |
| `fy2023/document.json` | Document metadata; the importer adds the PDF's SHA-256 |
| `walkthrough.py` | Scripted questions with automatic checks (also run in CI against the container) |
| `prepare.sh`, `env.py` | Create a writable demo corpus copy and a `.env` with random tokens |
| `make_fy2023_report.py` | Regenerates the PDF (`pip install reportlab`); output is byte-for-byte reproducible |

## Data at a glance (USD)

| | FY2023 (after import) | FY2024 | FY2025 |
| --- | --- | --- | --- |
| Revenue | 100.0M | 120.0M | 150.0M |
| Commercial / public sector | 68.0M / 32.0M | 84.0M / 36.0M | 108.0M / 42.0M |
| Operating income | 10.0M | 12.6M (restated from 13.2M) | 18.0M |
| Operating margin | 10.00% | 10.50% | 12.00% |
| Net income | 7.2M | 9.6M | 12.0M |

## Talk track (about 10 minutes)

Start with `make demo`, then open <http://127.0.0.1:8000> and paste the analyst token from `.env`.

1. **Cited answer.** Ask *Why did revenue grow from FY2024 to FY2025?* The answer gives 25.00% growth and management's drivers, with three sources showing document, revision and PDF page. Point out that the arithmetic is deterministic and no model writes the answer.
2. **Restatement.** Ask *What was FY2024 operating margin?* It returns 10.50%, using the restated operating income from the FY2025 report, and also cites the original 13.2M. This is the reconciliation work analysts do by hand today.
3. **Partial answers.** Ask *What was FY2023 and FY2024 revenue?* FY2024 is answered and FY2023 is listed as not answered. Nothing is dropped silently.
4. **Guardrails.** Ask *Forecast FY2026 revenue* (refused as forward-looking), then *What was FY2025 revenue in Europe?* (refused because "europe" isn't supported, rather than guessed).
5. **Entitlements.** Ask *Why did operating margin expand from FY2024 to FY2025?* as the analyst, then switch to the controller token. Only the controller sees the restricted board-pack note about bonus accruals.
6. **Ingestion.** Run `make demo-import`. The terminal shows the PDF being hashed and 7 reviewed facts validated and imported. Without a restart, ask *How did revenue change from FY2023 to FY2025?* to get 50.00%, cited to the new report.
7. **Audit.** Run `make demo-logs` and find the `northstar.audit` event for one of the questions: subject, role, question, and the exact fact ids cited.

Reset with `make demo-prepare`.
