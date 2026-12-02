import httpx
import pytest

from clinscribe.ingestion.client import RegistryClient, RegistryError
from tests.conftest import FakeRegistry, make_study

pytestmark = pytest.mark.req("R-001")

ARGS = {"query_cond": "heart failure", "advanced_filter": "X"}


def test_pagination_walks_every_page(fake_registry: FakeRegistry):
    client = fake_registry.client()
    seen, token = [], None
    while True:
        page = client.fetch_page(**ARGS, page_size=3, page_token=token)
        seen += page.studies
        token = page.next_page_token
        if token is None:
            break
    assert len(seen) == 7 and page.total_count == 7
    assert len(fake_registry.requests) == 3  # 3 + 3 + 1


@pytest.mark.parametrize("failure", [429, 500, 503, "drop"])
def test_temporary_failures_are_retried(fake_registry: FakeRegistry, failure):
    fake_registry.failures = [failure, failure]
    page = fake_registry.client().fetch_page(**ARGS, page_size=10)
    assert len(page.studies) == 7
    assert len(fake_registry.requests) == 3  # two failures, then success


def test_gives_up_after_max_retries(fake_registry: FakeRegistry):
    fake_registry.failures = [500] * 10
    with pytest.raises(RegistryError, match="gave up"):
        fake_registry.client(max_retries=3).fetch_page(**ARGS)
    assert len(fake_registry.requests) == 4  # first try + 3 retries


def test_permanent_errors_are_not_retried(fake_registry: FakeRegistry):
    fake_registry.failures = [400]
    with pytest.raises(RegistryError, match="HTTP 400"):
        fake_registry.client().fetch_page(**ARGS)
    assert len(fake_registry.requests) == 1


def test_backoff_doubles_and_respects_retry_after():
    sleeps: list[float] = []
    registry = FakeRegistry([make_study()])
    registry.failures = [500, 500, 500, 429]
    client = registry.client(sleep=sleeps.append, jitter=lambda: 0.0, backoff_base=1.0)
    client.fetch_page(**ARGS)
    assert sleeps == [1.0, 2.0, 4.0, 0.0]  # 1s, 2s, 4s, then Retry-After: 0


def test_backoff_is_capped():
    client = RegistryClient(
        http=httpx.Client(), backoff_base=1.0, backoff_cap=60.0, jitter=lambda: 0.0
    )
    assert client._backoff_delay(20, None) == 60.0


def test_self_imposed_gap_between_requests(fake_registry: FakeRegistry):
    now = [0.0]
    sleeps: list[float] = []

    def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    client = fake_registry.client(min_interval=1.0, sleep=sleep, clock=lambda: now[0])
    client.fetch_page(**ARGS, page_size=3)
    client.fetch_page(**ARGS, page_size=3, page_token="3")
    assert sleeps == [1.0]  # nothing before the first request, one second before the second
