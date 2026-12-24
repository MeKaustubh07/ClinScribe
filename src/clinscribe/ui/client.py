"""How the screen talks to the service: over HTTP, and no other way.

The screen never opens the database. Whatever it shows came from the API, and
whatever a reviewer does goes through the API, so the roles, the checks and the
audit trail cannot be skipped from here.
"""

import os
from typing import Any

import httpx

API_URL = os.environ.get("CLINSCRIBE_API_URL", "http://127.0.0.1:8000")
# Tests replace this with a client wired straight to the application.
http: httpx.Client | None = None


class ApiError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _client() -> httpx.Client:
    global http
    if http is None:
        # drafting searches, calls a model for each topic and checks every claim: 151 s
        # measured with a hosted database, so leave a wide margin
        http = httpx.Client(base_url=API_URL, timeout=600.0)
    return http


def call(method: str, path: str, token: str | None = None, **kwargs: Any) -> Any:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        response = _client().request(method, path, headers=headers, **kwargs)
    except httpx.HTTPError as error:
        raise ApiError(
            0, f"the service at {API_URL} did not answer ({type(error).__name__})"
        ) from error
    if response.status_code >= 400:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = response.text
        if isinstance(detail, list):  # a validation error lists each field
            detail = "; ".join(f"{'.'.join(map(str, d['loc'][1:]))}: {d['msg']}" for d in detail)
        raise ApiError(response.status_code, str(detail))
    return response.json()
