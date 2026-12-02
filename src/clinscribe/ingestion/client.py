"""HTTP client for the ClinicalTrials.gov API v2.

What it handles:
  * cursor pagination (`pageToken` in, `nextPageToken` out);
  * a self-imposed gap between requests (the registry documents no rate limit);
  * retries with exponential backoff and jitter for temporary failures
    (network errors, HTTP 429, HTTP 5xx), honouring `Retry-After`;
  * no retry for permanent errors (other 4xx), which raise at once.
"""

import random
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx

RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class RegistryError(RuntimeError):
    """The registry could not be read (after retries, or a permanent error)."""


@dataclass(frozen=True)
class Page:
    studies: list[dict[str, Any]]
    next_page_token: str | None
    total_count: int | None  # only present when the request asked for it


class RegistryClient:
    def __init__(
        self,
        base_url: str = "https://clinicaltrials.gov/api/v2",
        *,
        http: httpx.Client | None = None,
        user_agent: str = "clinscribe-ingest/0.1",
        min_interval: float = 1.0,
        max_retries: int = 5,
        backoff_base: float = 1.0,
        backoff_cap: float = 60.0,
        timeout: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        jitter: Callable[[], float] = random.random,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._http = http or httpx.Client(timeout=timeout, headers={"User-Agent": user_agent})
        self._min_interval = min_interval
        self._max_retries = max_retries
        self._backoff_base = backoff_base
        self._backoff_cap = backoff_cap
        # sleep, clock and jitter are injectable so tests run instantly and predictably
        self._sleep = sleep
        self._clock = clock
        self._jitter = jitter
        self._last_request_at: float | None = None

    # -- public API ---------------------------------------------------------

    def version(self) -> dict[str, Any]:
        """Returns e.g. {"apiVersion": "2.0.5", "dataTimestamp": "2026-12-01T10:00:04"}."""
        return self._get_json("/version", {})

    def fetch_page(
        self,
        *,
        query_cond: str,
        advanced_filter: str,
        page_size: int = 1000,
        page_token: str | None = None,
    ) -> Page:
        params: dict[str, str] = {
            "query.cond": query_cond,
            "filter.advanced": advanced_filter,
            "pageSize": str(page_size),
            "countTotal": "true",
        }
        if page_token:
            params["pageToken"] = page_token
        body = self._get_json("/studies", params)
        return Page(
            studies=body.get("studies", []),
            next_page_token=body.get("nextPageToken"),
            total_count=body.get("totalCount"),
        )

    # -- internals ----------------------------------------------------------

    def _throttle(self) -> None:
        if self._last_request_at is not None:
            wait = self._min_interval - (self._clock() - self._last_request_at)
            if wait > 0:
                self._sleep(wait)
        self._last_request_at = self._clock()

    def _backoff_delay(self, attempt: int, retry_after: str | None) -> float:
        if retry_after:
            try:
                return min(float(retry_after), self._backoff_cap)
            except ValueError:
                pass  # a date-format Retry-After: fall back to our own backoff
        # 1s, 2s, 4s, ... capped, plus up to 50% random jitter so that many
        # clients do not all retry at the same instant
        delay = min(self._backoff_base * (2**attempt), self._backoff_cap)
        return delay * (1 + 0.5 * self._jitter())

    def _get_json(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        last_problem = "no attempt made"
        for attempt in range(self._max_retries + 1):
            self._throttle()
            retry_after: str | None = None
            try:
                response = self._http.get(url, params=params)
            except httpx.TransportError as exc:  # timeouts, dropped connections
                last_problem = f"{type(exc).__name__}: {exc}"
            else:
                if response.status_code == 200:
                    try:
                        return response.json()
                    except ValueError:
                        last_problem = "response body was not valid JSON"
                elif response.status_code in RETRYABLE_STATUS:
                    last_problem = f"HTTP {response.status_code}"
                    retry_after = response.headers.get("Retry-After")
                else:
                    raise RegistryError(
                        f"HTTP {response.status_code} from {url}: {response.text[:200]}"
                    )
            if attempt < self._max_retries:
                self._sleep(self._backoff_delay(attempt, retry_after))
        raise RegistryError(
            f"gave up on {url} after {self._max_retries + 1} attempts: {last_problem}"
        )
