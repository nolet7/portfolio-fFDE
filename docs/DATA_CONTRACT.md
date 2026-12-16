# Corpus data contract (schema 2.0)

Source of truth: `app/schema.py`. Published JSON Schema: `schema/corpus.schema.json`. CI fails if the two drift.

## Layout

```
data/tenants/<tenant>/corpus.json     # one file per tenant; directory name must equal "tenant"
tests/fixtures/tenants/<tenant>/...   # test-only tenants, never shipped
```

Tenant ids match `^[a-z][a-z0-9-]{1,62}$`. The store rejects anything else, including path traversal attempts.

## Documents

| Field | Rule |
| --- | --- |
| `doc_id` | Unique within the tenant |
| `title`, `fiscal_year`, `period_end`, `filed_at` | `filed_at` must not precede `period_end` |
| `revision`, `supersedes` | A superseding document must have the same fiscal year and a higher revision. Superseded documents are never used for answers. |
| `sha256` | SHA-256 of the source file, computed by `register-document` / `import-facts --register-from` |
| `classification` | `public`, `internal`, `confidential` or `restricted` |
| `allowed_roles` | Roles (`analyst`, `controller`) entitled to see the document and its facts |

## Facts

| Field | Rule |
| --- | --- |
| `fact_id` | Unique within the tenant. Used as the citation id. |
| `doc_id` | Must reference a document in the same corpus |
| `fiscal_year` | The period the fact describes. It may be earlier than the document's year (comparatives and restatements), never later. |
| `period_type` | `annual` (quarterly facts are a planned extension) |
| `metric` | `revenue`, `operating_income`, `net_income` (numeric) or `revenue_drivers`, `margin_drivers` (narrative) |
| `segment` | `consolidated` by default. Segment facts must sum to the consolidated total from the same document, within 0.5%, in the same currency. |
| `basis` | `GAAP`, `IFRS` or `non-GAAP`. Answers use GAAP. |
| `value`, `currency` | Required for numeric metrics, forbidden for narrative ones. `value` is a decimal string in full currency units (floats are rejected). `currency` is ISO 4217. |
| `page`, `printed_page` | 1-based PDF page index, and the label printed on the page |
| `text` | The source sentence shown to the user |
| `extraction` | `method`, `extracted_by`, `reviewed_by` (must differ: four-eyes), `reviewed_at`, `confidence` |

## How answers use the data

1. Only documents the caller's role is entitled to see are considered.
2. Superseded document revisions are excluded.
3. For each (metric, fiscal year, segment, GAAP) item, the fact from the most recently filed document wins. Earlier filings with a different value are cited, and the answer states that the figure was restated.
4. Two equally recent filings that disagree make the item unresolved (`conflicting_disclosures`).
5. Ratios and growth require both inputs in the same currency (otherwise `currency_mismatch`).

## Changing data

```bash
python -m app.ingest import-facts --data-dir data/tenants --tenant northstar --doc-id ns-ar-fy2026 \
  --csv extracted/fy2026.csv --extracted-by parser@northstar.example --reviewed-by lead@northstar.example \
  --register-from extracted/fy2026-document.json
python -m app.ingest validate data/tenants
```

CSV columns: `fact_id, fiscal_year, metric, segment, basis, value, currency, page, printed_page, text, confidence`. The whole corpus is validated before the file is atomically replaced, so an invalid import writes nothing. Open a PR, which needs CODEOWNERS review for `data/`, and add golden evaluation cases for new disclosures. After deployment, a controller can call `POST /v1/admin/reload`. The service also picks up file changes automatically.
