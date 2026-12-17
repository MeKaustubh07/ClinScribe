"""Passwords and login tokens."""

from clinscribe.api.auth import User, hash_password, make_token, read_token, verify_password

SECRET = "s" * 40
USER = User("r.reviewer", frozenset({"reviewer", "auditor"}))


def test_a_password_is_stored_as_a_salted_hash_and_checked_against_it():
    stored = hash_password("correct horse")
    assert "correct horse" not in stored and stored.startswith("scrypt$")
    assert hash_password("correct horse") != stored  # a fresh salt every time
    assert verify_password("correct horse", stored)
    assert not verify_password("correct horsf", stored)
    for broken in ("", "plain", "md5$1$2$3$4$5", "scrypt$x$8$1$AAAA$AAAA"):
        assert not verify_password("anything", broken)


def test_a_token_names_its_user_until_it_expires():
    token = make_token(SECRET, USER, ttl_seconds=60, now=1000.0)
    assert read_token(SECRET, token, now=1059.0) == USER
    assert read_token(SECRET, token, now=1061.0) is None


def test_a_token_that_was_altered_or_signed_with_another_secret_is_refused():
    token = make_token(SECRET, USER, ttl_seconds=60, now=1000.0)
    body, signature = token.split(".")
    # give oneself the author role by rewriting the readable part
    forged = make_token(SECRET, User("r.reviewer", frozenset({"author"})), 60, now=1000.0)
    assert read_token(SECRET, f"{forged.split('.')[0]}.{signature}", now=1001.0) is None
    assert read_token("t" * 40, token, now=1001.0) is None
    for junk in ("", "abc", "a.b.c", f"{body}.", f".{signature}"):
        assert read_token(SECRET, junk, now=1001.0) is None
