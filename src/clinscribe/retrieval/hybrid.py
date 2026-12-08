"""The retriever the rest of the system calls: keyword + dense, fused, de-duplicated,
and optionally re-ordered by a reranker."""

from dataclasses import replace
from typing import Literal

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.retrieval.dense import DenseSearch
from clinscribe.retrieval.filters import sql_condition
from clinscribe.retrieval.fusion import reciprocal_rank_fusion
from clinscribe.retrieval.keyword import KeywordRetriever
from clinscribe.retrieval.rerank import Reranker
from clinscribe.retrieval.types import RetrievalFilters, ScoredPassage

Mode = Literal["hybrid", "keyword", "dense"]


class HybridRetriever:
    def __init__(
        self,
        session_factory: sessionmaker[Session],
        keyword: KeywordRetriever | None,
        dense: DenseSearch | None,
        *,
        candidates: int = 50,
        rrf_k: int = 60,
        reranker: Reranker | None = None,
        rerank_pool: int = 50,
    ) -> None:
        self._session_factory = session_factory
        self._keyword = keyword
        self._dense = dense
        self.candidates = candidates  # how many each leg contributes before fusion
        self.rrf_k = rrf_k
        self.reranker = reranker
        self.rerank_pool = rerank_pool  # how many fused candidates the reranker reads

    def search(
        self, query: str, filters: RetrievalFilters, k: int = 10, mode: Mode = "hybrid"
    ) -> list[ScoredPassage]:
        rankings: dict[str, list[str]] = {}
        if mode in ("hybrid", "keyword"):
            if self._keyword is None:
                raise ValueError("no keyword retriever configured")
            rankings["keyword"] = self._keyword.search(query, filters, self.candidates)
        if mode in ("hybrid", "dense"):
            if self._dense is None:
                raise ValueError("no dense retriever configured")
            rankings["dense"] = self._dense.search(query, filters, self.candidates)

        fused = reciprocal_rank_fusion(rankings, self.rrf_k)
        if not fused:
            return []
        rows = self._load(filters, [passage_id for passage_id, _, _ in fused])

        # Without a reranker the fused order is final, so k is enough. With one, keep a
        # larger pool: the reranker can only promote what it is given.
        wanted = max(k, self.rerank_pool) if self.reranker else k
        results: list[ScoredPassage] = []
        seen_criteria: set[str] = set()
        for passage_id, score, ranks in fused:
            row = rows.get(passage_id)
            if row is None or row.dup_key in seen_criteria:
                continue  # the same criterion from another trial is already in the list
            seen_criteria.add(row.dup_key)
            results.append(
                ScoredPassage(
                    passage_id=passage_id, raw_hash=row.raw_hash, nct_id=row.nct_id,
                    kind=row.kind, text=row.text, score=score,
                    support_count=row.support_count, ranks=ranks,
                )
            )  # fmt: skip
            if len(results) == wanted:
                break
        if self.reranker and results:
            scores = self.reranker.scores(query, [r.text for r in results])
            results = [replace(r, rerank_score=s) for r, s in zip(results, scores, strict=True)]
            # sorted() is stable: equal scores keep their fused order
            results = sorted(results, key=lambda r: -(r.rerank_score or 0.0))
        return results[:k]

    def _load(self, filters: RetrievalFilters, passage_ids: list[str]) -> dict:
        """Passage rows, each with the number of allowed trials using the same criterion."""
        where, params = sql_condition(filters)
        with self._session_factory() as session:
            rows = session.execute(
                text(
                    f"""
                    WITH allowed AS (
                        SELECT p.dup_key, p.nct_id
                        FROM passage p JOIN trial t ON t.nct_id = p.nct_id
                        WHERE {where}
                    )
                    SELECT p.id, p.raw_hash, p.nct_id, p.kind, p.text, p.dup_key,
                           (SELECT count(DISTINCT a.nct_id) FROM allowed a
                            WHERE a.dup_key = p.dup_key) AS support_count
                    FROM passage p
                    WHERE p.is_current AND p.id = ANY(CAST(:ids AS text[]))
                    """
                ),
                {**params, "ids": passage_ids},
            ).all()
        return {row.id: row for row in rows}
