# One image for the demo: the API and the review screen, with the two local search
# models baked in so a cold start does not download them.
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    CLINSCRIBE_MODEL_CACHE_DIR=/app/models
RUN pip install --no-cache-dir uv
WORKDIR /app

# dependencies first, so a change to the code does not reinstall them
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --frozen --no-dev --extra local --no-install-project

COPY src ./src
COPY migrations ./migrations
COPY alembic.ini ./
COPY examples ./examples
RUN uv sync --frozen --no-dev --extra local

# fetch the embedding model and the reranker now, into the image
RUN uv run python -c "from clinscribe.core.settings import get_settings; \
from clinscribe.retrieval.embedder import get_embedder; \
from clinscribe.retrieval.rerank import LocalReranker; \
s = get_settings(); get_embedder(s).embed(['warm up']); \
LocalReranker(s.local_rerank_model, s.model_cache_dir).scores('warm', ['up'])"

COPY deploy/start.sh ./deploy/start.sh
RUN chmod +x deploy/start.sh
EXPOSE 8080
CMD ["./deploy/start.sh"]
