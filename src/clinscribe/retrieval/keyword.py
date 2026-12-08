"""Keyword search, in two implementations behind one interface.

`PostgresKeyword` uses Postgres full-text search. Its ranking uses how often and how
close together the query words appear, but NOT how rare each word is across the
corpus (no inverse document frequency), so it is not BM25.

`BM25Keyword` is true BM25, built in memory when the application starts. The corpus
(about 24,000 short passages) is small enough for that.

Week 2 measures both on the same queries and keeps the better one.
"""

import math
import re
from collections import Counter, defaultdict
from typing import Protocol

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.retrieval.filters import TrialMeta, matches, sql_condition
from clinscribe.retrieval.types import RetrievalFilters


class KeywordRetriever(Protocol):
    name: str

    def search(self, query: str, filters: RetrievalFilters, k: int) -> list[str]:
        """Passage IDs, best first."""
        ...


class PostgresKeyword:
    """Kept for the week 2 comparison only; the default retriever uses BM25Keyword.

    BM25 found the right precedent more often and was about 25 times faster
    (docs/adr/0006-bm25-for-the-keyword-leg.md). This class stays so that the
    comparison can be re-run with `make baseline`.
    """

    name = "keyword_pg"

    def __init__(self, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    def search(self, query: str, filters: RetrievalFilters, k: int) -> list[str]:
        where, params = sql_condition(filters)
        with self._session_factory() as session:
            # plainto_tsquery stems the words and joins them with AND. A long query
            # would then match nothing, so the ANDs are turned into ORs.
            tsquery = session.scalar(
                text("SELECT replace(plainto_tsquery('english', :q)::text, '&', '|')"), {"q": query}
            )
            if not tsquery:
                return []
            rows = session.execute(
                text(
                    f"""
                    SELECT p.id
                    FROM passage p JOIN trial t ON t.nct_id = p.nct_id
                    WHERE {where} AND p.tsv @@ to_tsquery('english', :tsq)
                    ORDER BY ts_rank_cd(p.tsv, to_tsquery('english', :tsq), 32) DESC, p.id
                    LIMIT :k
                    """
                ),
                {**params, "tsq": tsquery, "k": k},
            )
            return [row[0] for row in rows]


# Keeps hyphenated and slashed terms whole ("nt-probnp", "ml/min") and keeps the
# comparison symbols, which default tokenisers throw away.
_TOKEN = re.compile(r"[a-z0-9]+(?:[-/.][a-z0-9]+)*|[<>≤≥]=?")
_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have", "in", "is",
    "it", "of", "on", "or", "that", "the", "to", "was", "were", "will", "with", "who", "which",
    "this", "these", "those", "not", "no",
})  # fmt: skip


def tokenize(text_: str) -> list[str]:
    tokens = []
    for token in _TOKEN.findall(text_.lower()):
        if token in _STOPWORDS:
            continue
        tokens.append(token)
        if "-" in token or "/" in token:  # also index the parts: "nt-probnp" -> "nt", "probnp"
            tokens.extend(part for part in re.split(r"[-/]", token) if part and part != token)
    return tokens


class BM25Keyword:
    """Okapi BM25.

    For each query term t in a passage d:

        idf(t) * tf * (k1 + 1) / (tf + k1 * (1 - b + b * len(d) / average_len))

    tf   = how often t appears in d
    idf  = high for rare terms, low for common ones
    k1   = how quickly repeated occurrences stop adding score (saturation)
    b    = how strongly long passages are penalised (length normalisation)
    """

    name = "keyword_bm25"

    def __init__(self, session_factory: sessionmaker[Session], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self._ids: list[str] = []
        self._meta: list[TrialMeta] = []
        self._lengths: list[int] = []
        self._postings: dict[str, list[tuple[int, int]]] = defaultdict(list)  # term -> (doc, tf)
        self._idf: dict[str, float] = {}
        self._average_length = 0.0
        self._load(session_factory)

    def _load(self, session_factory: sessionmaker[Session]) -> None:
        with session_factory() as session:
            rows = session.execute(
                text(
                    """
                    SELECT p.id, p.text, t.nct_id, t.family_id, t.phases, t.intervention_types,
                           t.first_posted, t.is_target_indication
                    FROM passage p JOIN trial t ON t.nct_id = p.nct_id
                    WHERE p.is_current ORDER BY p.id
                    """
                )
            ).all()
        for index, row in enumerate(rows):
            tokens = tokenize(row.text)
            self._ids.append(row.id)
            self._meta.append(
                TrialMeta(
                    nct_id=row.nct_id, family_id=row.family_id, phases=frozenset(row.phases),
                    intervention_types=frozenset(row.intervention_types),
                    first_posted=row.first_posted, is_target_indication=row.is_target_indication,
                )
            )  # fmt: skip
            self._lengths.append(len(tokens))
            for term, frequency in Counter(tokens).items():
                self._postings[term].append((index, frequency))
        count = len(self._ids)
        self._average_length = sum(self._lengths) / count if count else 0.0
        for term, postings in self._postings.items():
            containing = len(postings)
            self._idf[term] = math.log(1 + (count - containing + 0.5) / (containing + 0.5))

    def search(self, query: str, filters: RetrievalFilters, k: int) -> list[str]:
        scores: dict[int, float] = defaultdict(float)
        allowed: dict[int, bool] = {}  # filter result per passage, computed once per search
        for term in set(tokenize(query)):
            idf = self._idf.get(term)
            if idf is None:
                continue
            for index, frequency in self._postings[term]:
                if index not in allowed:
                    allowed[index] = matches(self._meta[index], filters)
                if not allowed[index]:
                    continue
                norm = 1 - self.b + self.b * self._lengths[index] / self._average_length
                scores[index] += idf * frequency * (self.k1 + 1) / (frequency + self.k1 * norm)
        best = sorted(scores, key=lambda index: (-scores[index], self._ids[index]))[:k]
        return [self._ids[index] for index in best]
