.PHONY: setup db migrate ingest embed baseline test lint rtm

setup:        ## install dependencies (including the local embedding model library)
	uv sync --extra local

db:           ## start the local database
	docker compose up -d db

migrate:      ## create or update the tables
	uv run alembic upgrade head

ingest:       ## fetch heart-failure Phase 2/3 trials and parse their criteria
	uv run clinscribe ingest

embed:        ## compute embeddings for all passages (local model by default; safe to re-run)
	uv run clinscribe embed

baseline:     ## measure retrieval: both keyword searches, dense, and hybrid
	uv run clinscribe eval-retrieval --mode keyword --keyword pg
	uv run clinscribe eval-retrieval --mode keyword --keyword bm25
	uv run clinscribe eval-retrieval --mode dense
	uv run clinscribe eval-retrieval --mode hybrid --keyword bm25
	uv run clinscribe eval-retrieval --mode hybrid --keyword bm25 --no-family-exclusion

test:         ## run all tests (integration tests are skipped if no database is reachable)
	uv run pytest -q

lint:
	uv run ruff check . && uv run ruff format --check . && uv run mypy

rtm:          ## rebuild the requirements traceability matrix from test markers
	uv run python scripts/build_rtm.py
