"""Dense (embedding) search: find the passages whose vectors are closest to the query's.

This is EXACT search: Postgres compares the query with every allowed row. At 24,000
rows that takes milliseconds and gives perfect recall, so there is no approximate
index to tune. Revisit above roughly 500,000 rows.
"""

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.retrieval.embedder import Embedder, to_pgvector
from clinscribe.retrieval.filters import sql_condition
from clinscribe.retrieval.types import RetrievalFilters


class DenseSearch:
    name = "dense"

    def __init__(self, session_factory: sessionmaker[Session], embedder: Embedder) -> None:
        self._session_factory = session_factory
        self._embedder = embedder

    def search(self, query: str, filters: RetrievalFilters, k: int) -> list[str]:
        where, params = sql_condition(filters)
        query_vector = to_pgvector(self._embedder.embed([query])[0])
        with self._session_factory() as session:
            rows = session.execute(
                text(
                    f"""
                    SELECT p.id
                    FROM passage p
                    JOIN trial t ON t.nct_id = p.nct_id
                    JOIN passage_embedding e
                      ON e.passage_id = p.id AND e.raw_hash = p.raw_hash AND e.model = :model
                    WHERE {where}
                    ORDER BY e.embedding <=> CAST(:q AS vector), p.id   -- <=> is cosine distance
                    LIMIT :k
                    """
                ),
                {**params, "model": self._embedder.model, "q": query_vector, "k": k},
            )
            return [row[0] for row in rows]
