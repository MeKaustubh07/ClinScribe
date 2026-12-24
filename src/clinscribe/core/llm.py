"""Calling a language model, behind one interface.

    BedrockProvider  Amazon Bedrock, Converse API
    FakeProvider     a function you supply; used by every test, costs nothing
    CachingProvider  wraps another provider and remembers answers in the database

Every call asks for *structured output*: the caller passes a Pydantic class, the
model must return an object of that shape, and the provider validates it before
handing it back. A schema guarantees shape, never truth.

`Budget` is the spending stop. Each call's cost is added to it, and a call that
would start after the limit is reached raises `BudgetExceeded` instead.
"""

import os
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from pydantic import BaseModel
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.core.hashing import content_hash
from clinscribe.core.models import LLMCache


@dataclass(frozen=True)
class ModelConfig:
    """Which model, and how it is asked. Recorded with every run."""

    name: str  # our short name: "haiku" or "sonnet"
    model_id: str  # what the provider calls it
    input_usd_per_million: float
    output_usd_per_million: float
    max_tokens: int = 2000
    temperature: float = (
        0.0  # the least random setting: the same prompt gives nearly the same draft
    )

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (
            input_tokens * self.input_usd_per_million + output_tokens * self.output_usd_per_million
        ) / 1_000_000


@dataclass(frozen=True)
class LLMResult:
    data: dict[str, Any]  # already validated against the schema that was asked for
    input_tokens: int
    output_tokens: int
    latency_ms: float
    model_id: str
    cost_usd: float
    cached: bool = False


class LLMProvider(Protocol):
    def generate(
        self, system: str, user: str, schema: type[BaseModel], config: ModelConfig
    ) -> LLMResult: ...


class BudgetExceeded(RuntimeError):
    pass


class Budget:
    """A running total with a limit. Safe to share between threads."""

    def __init__(self, max_usd: float | None = None) -> None:
        self.max_usd = max_usd
        self.spent_usd = 0.0
        self.input_tokens = 0
        self.output_tokens = 0
        self.calls = 0
        self.cached_calls = 0
        self._lock = threading.Lock()

    def check(self) -> None:
        with self._lock:
            if self.max_usd is not None and self.spent_usd >= self.max_usd:
                raise BudgetExceeded(
                    f"stopped: ${self.spent_usd:.4f} spent, the limit is ${self.max_usd:.2f}"
                )

    def add(self, result: LLMResult) -> None:
        with self._lock:
            self.calls += 1
            self.cached_calls += result.cached
            self.input_tokens += result.input_tokens
            self.output_tokens += result.output_tokens
            self.spent_usd += result.cost_usd


class FakeProvider:
    """Answers with whatever `handler(system, user, schema)` returns.

    The answer goes through the same validation as a real one, so a test that
    returns the wrong shape fails the same way a misbehaving model would.
    """

    def __init__(
        self,
        handler: Callable[[str, str, type[BaseModel]], dict[str, Any]],
        tokens: tuple[int, int] = (1000, 200),
    ) -> None:
        self._handler = handler
        self._tokens = tokens
        self.calls: list[tuple[str, str]] = []

    def generate(
        self, system: str, user: str, schema: type[BaseModel], config: ModelConfig
    ) -> LLMResult:
        self.calls.append((system, user))
        data = schema.model_validate(self._handler(system, user, schema)).model_dump()
        tokens_in, tokens_out = self._tokens
        return LLMResult(
            data=data, input_tokens=tokens_in, output_tokens=tokens_out, latency_ms=0.0,
            model_id=config.model_id, cost_usd=config.cost(tokens_in, tokens_out),
        )  # fmt: skip


class BedrockProvider:
    """Amazon Bedrock's Converse API.

    Structured output is obtained by tool calling: the schema is described as the
    parameters of one "tool", and the model is required to call it. Its arguments
    are the object we asked for.
    """

    TOOL_NAME = "record_result"
    # Errors that are worth a second try. Access to a model can take a while to reach
    # every server after it is granted, which shows up as "not found" on some calls.
    TRANSIENT = ("ResourceNotFoundException", "ThrottlingException", "ServiceUnavailableException",
                 "ModelTimeoutException", "InternalServerException")  # fmt: skip

    def __init__(
        self,
        region: str,
        api_key: str | None = None,
        client: Any = None,
        attempts: int = 3,
        wait_seconds: float = 2.0,
    ) -> None:
        self._attempts = attempts
        self._wait_seconds = wait_seconds
        # The first secure connection is made by one thread alone. Several threads
        # opening their first connection at the same instant crashed the interpreter
        # inside the TLS library's certificate check (seen twice; the crash report
        # pointed there). Once one connection has been verified, the rest are safe.
        self._first_call = threading.Lock()
        self._connected = False
        if client is None:
            import boto3  # imported here so tests need no AWS configuration
            from botocore.config import Config

            if api_key:
                # A Bedrock API key is read by the AWS library from this variable.
                os.environ["AWS_BEARER_TOKEN_BEDROCK"] = api_key
            client = boto3.client(
                "bedrock-runtime",
                region_name=region,
                config=Config(retries={"max_attempts": 6, "mode": "adaptive"}, read_timeout=120),
            )
        self._client = client

    def generate(
        self, system: str, user: str, schema: type[BaseModel], config: ModelConfig
    ) -> LLMResult:
        request = {
            "modelId": config.model_id,
            "system": [{"text": system}],
            "messages": [{"role": "user", "content": [{"text": user}]}],
            "inferenceConfig": {"maxTokens": config.max_tokens, "temperature": config.temperature},
            "toolConfig": {
                "tools": [
                    {
                        "toolSpec": {
                            "name": self.TOOL_NAME,
                            "description": "Record the result in the required structure.",
                            "inputSchema": {"json": schema.model_json_schema()},
                        }
                    }
                ],
                "toolChoice": {"tool": {"name": self.TOOL_NAME}},
            },
        }
        begin = time.perf_counter()
        for attempt in range(1, self._attempts + 1):
            try:
                if self._connected:
                    response = self._client.converse(**request)
                else:
                    with self._first_call:
                        response = self._client.converse(**request)
                        self._connected = True
                break
            except Exception as error:
                if type(error).__name__ not in self.TRANSIENT or attempt == self._attempts:
                    raise
                time.sleep(self._wait_seconds * attempt)  # 2 s, then 4 s
        latency_ms = (time.perf_counter() - begin) * 1000
        blocks = response["output"]["message"]["content"]
        arguments = next((b["toolUse"]["input"] for b in blocks if "toolUse" in b), None)
        if arguments is None:
            raise ValueError(f"the model returned no structured result: {blocks!r:.300}")
        data = schema.model_validate(arguments).model_dump()
        usage = response["usage"]
        return LLMResult(
            data=data, input_tokens=usage["inputTokens"], output_tokens=usage["outputTokens"],
            latency_ms=latency_ms, model_id=config.model_id,
            cost_usd=config.cost(usage["inputTokens"], usage["outputTokens"]),
        )  # fmt: skip


class AnthropicProvider:
    """The same models through their maker's own API, for where a Bedrock key will not
    do: Bedrock API keys expire after hours or days, and a public demo cannot stop
    working when one does.

    Structured output is obtained the same way as on Bedrock: the schema is the
    parameters of one tool, and the model is required to call it. Retries on rate
    limits and server errors are the client library's; none are added here.
    """

    TOOL_NAME = "record_result"

    def __init__(self, api_key: str | None = None, client: Any = None) -> None:
        if client is None:
            import anthropic  # imported here so tests need no account

            client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
        self._client = client

    def generate(
        self, system: str, user: str, schema: type[BaseModel], config: ModelConfig
    ) -> LLMResult:
        begin = time.perf_counter()
        response = self._client.messages.create(
            model=config.model_id,
            max_tokens=config.max_tokens,
            extra_body={"temperature": config.temperature},  # no named argument for it since 1.0
            system=system,
            messages=[{"role": "user", "content": user}],
            tools=[
                {
                    "name": self.TOOL_NAME,
                    "description": "Record the result in the required structure.",
                    "input_schema": schema.model_json_schema(),
                }
            ],
            tool_choice={"type": "tool", "name": self.TOOL_NAME},
        )
        latency_ms = (time.perf_counter() - begin) * 1000
        if response.stop_reason in ("max_tokens", "refusal"):
            # a cut-off answer can be valid-looking and incomplete; do not use it
            raise ValueError(f"the model stopped early ({response.stop_reason})")
        arguments = next((b.input for b in response.content if b.type == "tool_use"), None)
        if arguments is None:
            raise ValueError(f"the model returned no structured result: {response.content!r:.300}")
        data = schema.model_validate(arguments).model_dump()
        used_in, used_out = response.usage.input_tokens, response.usage.output_tokens
        return LLMResult(
            data=data, input_tokens=used_in, output_tokens=used_out, latency_ms=latency_ms,
            model_id=config.model_id, cost_usd=config.cost(used_in, used_out),
        )  # fmt: skip


class CachingProvider:
    """Remembers answers, keyed by a hash of everything that determines them.

    While a prompt is being developed, the same request is sent many times. The
    first is paid for; repeats are read from the `llm_cache` table and cost nothing.
    Change one character of the prompt and the key changes, so a stale answer is
    never returned.
    """

    def __init__(self, inner: LLMProvider, session_factory: sessionmaker[Session]) -> None:
        self._inner = inner
        self._session_factory = session_factory

    @staticmethod
    def key(system: str, user: str, schema: type[BaseModel], config: ModelConfig) -> str:
        return content_hash(
            {
                "model_id": config.model_id, "max_tokens": config.max_tokens,
                "temperature": config.temperature, "system": system, "user": user,
                "schema": schema.model_json_schema(),
            }
        )  # fmt: skip

    def generate(
        self, system: str, user: str, schema: type[BaseModel], config: ModelConfig
    ) -> LLMResult:
        key = self.key(system, user, schema, config)
        with self._session_factory() as session:
            row = session.get(LLMCache, key)
        if row is not None:
            return LLMResult(
                data=schema.model_validate(row.response).model_dump(),
                input_tokens=row.input_tokens, output_tokens=row.output_tokens,
                latency_ms=0.0, model_id=config.model_id, cost_usd=0.0, cached=True,
            )  # fmt: skip
        result = self._inner.generate(system, user, schema, config)
        with self._session_factory.begin() as session:
            session.execute(
                insert(LLMCache)
                .values(
                    key=key, model_id=config.model_id, response=result.data,
                    input_tokens=result.input_tokens, output_tokens=result.output_tokens,
                )
                .on_conflict_do_nothing()  # two threads asked the same thing at once
            )  # fmt: skip
        return result


def provider_and_models(settings: Any) -> tuple[LLMProvider, dict[str, ModelConfig]]:
    """The provider named in settings, and the two models as that provider calls them.
    The prices are the same on both; the model names are not."""
    if settings.llm_provider == "anthropic":
        provider: LLMProvider = AnthropicProvider(settings.anthropic_api_key)
        ids = {
            "haiku": settings.anthropic_haiku_model_id,
            "sonnet": settings.anthropic_sonnet_model_id,
        }
    elif settings.llm_provider == "bedrock":
        provider = BedrockProvider(settings.aws_region, settings.bedrock_api_key)
        ids = {"haiku": settings.haiku_model_id, "sonnet": settings.sonnet_model_id}
    else:
        raise ValueError("llm_provider must be bedrock or anthropic")
    prices = {"haiku": settings.haiku_prices, "sonnet": settings.sonnet_prices}
    return provider, {name: ModelConfig(name, ids[name], *prices[name]) for name in ids}
