"""Second-stage ranking: read the query and each candidate together and re-order.

The first stage (keyword + dense) is fast because it compares a query with passages
that were indexed in advance, without ever reading the two side by side. A reranker
is a "cross-encoder": it takes one (query, passage) pair as a single input and
returns one relevance score. That is far more accurate and far slower, so it is
only run on the short list the first stage produced.

    LocalReranker    a small open cross-encoder run on this machine
    OverlapReranker  a stand-in for tests: counts shared words
"""

from typing import Protocol


class Reranker(Protocol):
    name: str  # recorded in the run configuration

    def scores(self, query: str, texts: list[str]) -> list[float]:
        """One score per text, in the same order. Higher means more relevant."""
        ...


class LocalReranker:
    def __init__(self, model: str, cache_dir: str) -> None:
        # imported here: an optional dependency (the `local` extra)
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        self.name = model
        self._engine = TextCrossEncoder(model, cache_dir=cache_dir)

    def scores(self, query: str, texts: list[str]) -> list[float]:
        return [float(score) for score in self._engine.rerank(query, texts)]


class OverlapReranker:
    """Share of the query's words that appear in the text. Meaningless as a model,
    but deterministic, so the plumbing can be tested without downloading one."""

    name = "overlap"

    def scores(self, query: str, texts: list[str]) -> list[float]:
        wanted = set(query.lower().split())
        return [len(wanted & set(t.lower().split())) / (len(wanted) or 1) for t in texts]
