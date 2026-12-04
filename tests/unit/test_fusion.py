import pytest

from clinscribe.retrieval.fusion import reciprocal_rank_fusion

pytestmark = pytest.mark.req("R-010")


def test_hand_computed_example():
    """The worked example from the guide (chapter 4), with k = 60."""
    keyword = ["A"] + [f"k{i}" for i in range(3)] + ["B"]  # A is 1st, B is 5th
    dense = ["C"] + [f"d{i}" for i in range(2)] + ["B"] + [f"e{i}" for i in range(25)] + ["A"]
    assert dense.index("B") + 1 == 4 and dense.index("A") + 1 == 30

    fused = {item: (score, ranks) for item, score, ranks in
             reciprocal_rank_fusion({"keyword": keyword, "dense": dense})}  # fmt: skip

    assert fused["A"][0] == pytest.approx(1 / 61 + 1 / 90)  # 0.0275
    assert fused["B"][0] == pytest.approx(1 / 65 + 1 / 64)  # 0.0310
    assert fused["C"][0] == pytest.approx(1 / 61)  # 0.0164, found by one method only
    assert fused["B"][0] > fused["A"][0] > fused["C"][0]  # agreement beats one first place
    assert fused["B"][1] == {"keyword": 5, "dense": 4}
    assert fused["C"][1] == {"dense": 1}


def test_order_is_best_first_and_deterministic_on_ties():
    result = reciprocal_rank_fusion({"x": ["b", "a"], "y": ["a", "b"]})
    assert [item for item, _, _ in result] == ["a", "b"]  # equal scores: ordered by ID
    assert result[0][1] == result[1][1]


def test_k_damps_the_top_ranks():
    first, second = reciprocal_rank_fusion({"x": ["a", "b"]}, k=0)[:2]
    assert first[1] / second[1] == pytest.approx(2.0)  # with k = 0, rank 1 is worth double rank 2
    first, second = reciprocal_rank_fusion({"x": ["a", "b"]}, k=60)[:2]
    assert first[1] / second[1] == pytest.approx(62 / 61)  # with k = 60, almost the same


def test_empty_input_and_repeated_ids():
    assert reciprocal_rank_fusion({}) == []
    assert reciprocal_rank_fusion({"x": []}) == []
    (only,) = reciprocal_rank_fusion({"x": ["a", "a"]})
    assert only[1] == pytest.approx(1 / 61)  # counted once, at its best rank
