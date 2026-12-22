"""Who is asking, and what they may do. Deliberately small.

The audit trail is only as good as the name on each event, so every request that
changes or reads anything must come from a known user.

    passwords   stored as scrypt hashes (slow on purpose, salted), never as text
    tokens      after a login the client holds a signed token: the user's name, roles
                and an expiry time, followed by an HMAC of those under a server secret.
                The server keeps no session table; it recomputes the HMAC to check that
                the token is one it issued and has not been altered.
    roles       author (may ask for a draft), reviewer (may decide on claims and export),
                auditor (may read and verify the audit trail)

Users are listed in configuration, not in a table: this is a single-team tool, and a
user table would need its own administration screen. A deployment would put an
identity provider in front instead; the rest of the service only ever sees `User`.
"""

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

ROLES = ("author", "reviewer", "auditor")
_N, _R, _P = 2**14, 8, 1  # scrypt cost settings: about 50 ms and 16 MB per check


GUEST_PREFIX = "guest-"  # no configured user may have a name that starts like this


@dataclass(frozen=True)
class User:
    name: str
    roles: frozenset[str]

    @property
    def is_guest(self) -> bool:
        return self.name.startswith(GUEST_PREFIX)


def new_guest() -> User:
    """A visitor with no account: a random name, and every role, but (enforced by the
    service) only over drafts they made themselves."""
    return User(f"{GUEST_PREFIX}{secrets.token_hex(4)}", frozenset(ROLES))


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(data: str) -> bytes:
    return base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        found = hashlib.scrypt(
            password.encode(), salt=_unb64(salt), n=int(n), r=int(r), p=int(p), dklen=32
        )
        # compare_digest takes the same time wherever the first difference is, so the
        # time a wrong guess takes says nothing about how close it was
        return hmac.compare_digest(found, _unb64(digest))
    except (ValueError, TypeError):
        return False


def make_token(secret: str, user: User, ttl_seconds: int, now: float | None = None) -> str:
    payload = {
        "sub": user.name,
        "roles": sorted(user.roles),
        "exp": int((now if now is not None else time.time()) + ttl_seconds),
    }
    body = _b64(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    return f"{body}.{_sign(secret, body)}"


def read_token(secret: str, token: str, now: float | None = None) -> User | None:
    """The user a token names, or None if it is not ours, was altered, or has expired."""
    try:
        body, signature = token.split(".")
        if not hmac.compare_digest(signature, _sign(secret, body)):
            return None
        payload = json.loads(_unb64(body))
        if payload["exp"] < (now if now is not None else time.time()):
            return None
        return User(str(payload["sub"]), frozenset(payload["roles"]))
    except (ValueError, KeyError, TypeError):
        return None


def _sign(secret: str, body: str) -> str:
    return _b64(hmac.new(secret.encode(), body.encode("ascii"), hashlib.sha256).digest())
