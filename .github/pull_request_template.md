## Summary

## Checklist
- [ ] Tests added or updated; `coverage report` stays at or above 90%
- [ ] `python -m evaluation` passes (add golden cases for new question types)
- [ ] Corpus changes pass `python -m app.ingest validate data/tenants` and carry an independent reviewer
- [ ] API changes regenerated `docs/openapi.json` (`python -m tests.test_contract --write`) and are backwards compatible or versioned
- [ ] No secrets, real customer data or PII committed
