.PHONY: setup db migrate ingest test lint rtm

setup:        ## install dependencies
	uv sync

db:           ## start the local database
	docker compose up -d db

migrate:      ## create or update the tables
	uv run alembic upgrade head

ingest:       ## fetch heart-failure Phase 2/3 trials and parse their criteria
	uv run clinscribe ingest

test:         ## run all tests (integration tests are skipped if no database is reachable)
	uv run pytest -q

lint:
	uv run ruff check . && uv run ruff format --check . && uv run mypy

rtm:          ## rebuild the requirements traceability matrix from test markers
	uv run python scripts/build_rtm.py
