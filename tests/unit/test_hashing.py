import pytest

from clinscribe.core.hashing import canonical_json, content_hash


@pytest.mark.req("R-003")
def test_key_order_does_not_change_the_hash():
    assert content_hash({"a": 1, "b": [1, 2]}) == content_hash({"b": [1, 2], "a": 1})


@pytest.mark.req("R-003")
def test_any_change_changes_the_hash():
    assert content_hash({"text": "LVEF <= 40%"}) != content_hash({"text": "LVEF >= 40%"})


@pytest.mark.req("R-003")
def test_hash_is_pinned():
    """A fixed expected value: if serialisation ever drifts, stored hashes would stop matching."""
    assert canonical_json({"b": "é", "a": 1}) == '{"a":1,"b":"é"}'.encode()
    assert (
        content_hash({"b": "é", "a": 1})
        == "09ad9fd2fb648cb2f62141215828ea00a62c299db05d20aa9ade2f527a301cc6"
    )
