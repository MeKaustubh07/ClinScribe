import pytest

from clinscribe.evaluation.stats import bootstrap_ci, mean, percentile
from clinscribe.retrieval.embedder import HashEmbedder, to_pgvector
from clinscribe.retrieval.keyword import tokenize


@pytest.mark.req("R-010")
def test_tokenizer_keeps_clinical_terms_and_symbols():
    tokens = tokenize("NT-proBNP ≥ 600 pg/mL and eGFR <30")
    assert "nt-probnp" in tokens and "probnp" in tokens  # whole term and its parts
    assert "pg/ml" in tokens and "≥" in tokens and "<" in tokens
    assert "600" in tokens and "30" in tokens
    assert "and" not in tokens  # stop word


@pytest.mark.req("R-010")
def test_hash_embedder_is_deterministic_and_unit_length():
    embedder = HashEmbedder()
    first, second = embedder.embed(["LVEF below 40%", "LVEF below 40%"])
    assert first == second
    assert sum(value * value for value in first) == pytest.approx(1.0)
    assert to_pgvector([0.5, -1.0]) == "[0.5,-1]"


@pytest.mark.req("R-012")
def test_percentile_and_mean():
    assert mean([1, 2, 3]) == 2
    assert percentile([10, 20, 30, 40, 50], 0.5) == 30
    assert percentile([10, 20], 0.95) == pytest.approx(19.5)


@pytest.mark.req("R-012")
def test_bootstrap_interval_contains_the_mean_and_is_reproducible():
    values = [0.0, 0.2, 0.4, 0.5, 0.6, 0.8, 1.0, 1.0]
    low, high = bootstrap_ci(values)
    assert low < mean(values) < high
    assert (low, high) == bootstrap_ci(values)  # fixed seed
    assert bootstrap_ci([0.7] * 10) == (pytest.approx(0.7), pytest.approx(0.7))  # no spread
