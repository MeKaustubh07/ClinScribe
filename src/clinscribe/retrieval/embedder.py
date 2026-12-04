"""Turning text into vectors, behind one interface with three implementations.

    LocalEmbedder    a small open model run on this machine (no account, no cost)
    BedrockEmbedder  Amazon Titan Text Embeddings V2 on Amazon Bedrock
    HashEmbedder     a stand-in for tests: deterministic, instant, meaningless

Vectors are stored per (passage, model), so models can coexist and be compared.
"""

import hashlib
import json
import math
from collections.abc import Callable
from typing import Any, Protocol

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.core.settings import Settings


class Embedder(Protocol):
    model: str  # stored with every vector; a query must use the same model as the passages

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def _normalise(vector: list[float]) -> list[float]:
    """Scale to length 1, so cosine similarity is just the dot product."""
    length = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [value / length for value in vector]


class HashEmbedder:
    """Each word switches on a few fixed positions. Texts sharing words get similar
    vectors, which is enough to test the plumbing without a real model."""

    def __init__(self, dimensions: int = 64) -> None:
        self.model = f"hash-{dimensions}"
        self._dimensions = dimensions

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text_ in texts:
            vector = [0.0] * self._dimensions
            for word in text_.lower().split():
                digest = hashlib.sha256(word.encode()).digest()
                for byte in digest[:3]:
                    vector[byte % self._dimensions] += 1.0
            vectors.append(_normalise(vector))
        return vectors


class LocalEmbedder:
    def __init__(self, model: str, cache_dir: str) -> None:
        from fastembed import TextEmbedding  # imported here: an optional dependency

        self.model = model
        self._engine = TextEmbedding(model, cache_dir=cache_dir)

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [_normalise([float(v) for v in vector]) for vector in self._engine.embed(texts)]


class BedrockEmbedder:
    """Amazon Titan Text Embeddings V2. One request per text (the model takes one input)."""

    def __init__(self, model: str, region: str, client: Any = None, dimensions: int = 1024):
        self.model = model
        self._dimensions = dimensions
        if client is None:
            import boto3  # imported here so tests need no AWS configuration

            client = boto3.client("bedrock-runtime", region_name=region)
        self._client = client

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        for text_ in texts:
            body = {"inputText": text_, "dimensions": self._dimensions, "normalize": True}
            response = self._client.invoke_model(modelId=self.model, body=json.dumps(body))
            vectors.append(json.loads(response["body"].read())["embedding"])
        return vectors


def get_embedder(settings: Settings) -> Embedder:
    if settings.embedder == "local":
        return LocalEmbedder(settings.local_embedding_model, settings.model_cache_dir)
    if settings.embedder == "bedrock":
        return BedrockEmbedder(settings.bedrock_embedding_model, settings.aws_region)
    if settings.embedder == "hash":
        return HashEmbedder()
    raise ValueError(f"unknown embedder: {settings.embedder!r}")


def to_pgvector(vector: list[float]) -> str:
    """pgvector's text form: '[0.1,0.2,...]'."""
    return "[" + ",".join(f"{value:.7g}" for value in vector) + "]"


def embed_corpus(
    session_factory: sessionmaker[Session],
    embedder: Embedder,
    *,
    batch_size: int = 64,
    progress: Callable[[int, int], None] | None = None,
) -> int:
    """Embed every current passage that has no vector for this model yet.

    Safe to interrupt and run again: each batch is committed, and passages that
    already have a vector are skipped. Returns the number embedded in this call.
    """
    missing_sql = text(
        """
        SELECT p.id, p.raw_hash, p.text FROM passage p
        WHERE p.is_current AND NOT EXISTS (
            SELECT 1 FROM passage_embedding e
            WHERE e.passage_id = p.id AND e.raw_hash = p.raw_hash AND e.model = :model)
        ORDER BY p.id
        """
    )
    with session_factory() as session:
        missing = session.execute(missing_sql, {"model": embedder.model}).all()
    done = 0
    for start in range(0, len(missing), batch_size):
        batch = missing[start : start + batch_size]
        vectors = embedder.embed([row.text for row in batch])
        with session_factory.begin() as session:
            session.execute(
                text(
                    "INSERT INTO passage_embedding (passage_id, raw_hash, model, embedding) "
                    "VALUES (:id, :raw_hash, :model, CAST(:embedding AS vector)) "
                    "ON CONFLICT DO NOTHING"
                ),
                [
                    {"id": row.id, "raw_hash": row.raw_hash, "model": embedder.model,
                     "embedding": to_pgvector(vector)}
                    for row, vector in zip(batch, vectors, strict=True)
                ],
            )  # fmt: skip
        done += len(batch)
        if progress:
            progress(done, len(missing))
    return done
