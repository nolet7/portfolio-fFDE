# Demo and developer shortcuts. Requires Docker (with Compose) and python3.
CORPUS_DIR ?= ./var/demo-data
export CORPUS_DIR

.PHONY: help demo demo-env demo-prepare demo-up demo-import demo-walkthrough demo-logs demo-down check

help:
	@echo "make demo             build, start and run the scripted walkthrough"
	@echo "make demo-import      import the FY2023 annual report into the running demo"
	@echo "make demo-walkthrough re-run the scripted questions"
	@echo "make demo-logs        follow JSON logs (operational + audit)"
	@echo "make demo-down        stop the demo"
	@echo "make check            run every CI quality gate locally"

demo: demo-env demo-prepare demo-up demo-walkthrough

demo-env:
	@python3 demo/env.py

demo-prepare:
	@./demo/prepare.sh $(CORPUS_DIR)

demo-up:
	docker compose up -d --build --wait analyzer
	@echo "Dashboard: http://127.0.0.1:$${PORT:-8000}  (tokens are in .env)"

demo-import:
	HOST_UID=$$(id -u) HOST_GID=$$(id -g) docker compose run --rm ingest import-facts \
		--data-dir /srv/corpus --tenant northstar --doc-id ns-ar-fy2023 \
		--csv demo/fy2023/facts.csv --register-from demo/fy2023/document.json \
		--extracted-by table-parser@northstar.example --reviewed-by fpa-lead@northstar.example \
		--reviewed-at 2024-03-20
	HOST_UID=$$(id -u) HOST_GID=$$(id -g) docker compose run --rm ingest validate /srv/corpus

demo-walkthrough:
	@python3 demo/walkthrough.py

demo-logs:
	docker compose logs -f analyzer

demo-down:
	docker compose down

check:
	ruff check . && ruff format --check . && mypy
	bandit -q -c pyproject.toml -r app evaluation.py
	pip-audit --strict --require-hashes --disable-pip -r requirements.txt
	python -m app.ingest schema schema/corpus.schema.json --check
	python -m app.ingest validate data/tenants
	coverage run -m unittest discover -s tests -t . && coverage report
	python -m evaluation
