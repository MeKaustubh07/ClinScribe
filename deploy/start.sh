#!/bin/sh
# Starts the API (inside the container only) and the review screen (the public port).
# The screen reaches the system through the API and in no other way.
set -e
uv run --no-sync clinscribe serve --host 127.0.0.1 --port 8000 \
    --model "${CLINSCRIBE_DRAFT_MODEL:-haiku}" &
export CLINSCRIBE_API_URL=http://127.0.0.1:8000
exec uv run --no-sync streamlit run src/clinscribe/ui/app.py \
    --server.port "${PORT:-8080}" --server.address 0.0.0.0 --server.headless true \
    --browser.gatherUsageStats false
