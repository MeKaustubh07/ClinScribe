"""Putting the real service together from settings: database, search, models, limits.

One place, used by `clinscribe serve` and by the single-process demo entry point, so
the two cannot drift apart.
"""

import threading
from collections.abc import Callable
from dataclasses import replace

from fastapi import FastAPI

from clinscribe.api.app import Demo, create_app
from clinscribe.core.db import make_session_factory
from clinscribe.core.llm import CachingProvider, provider_and_models
from clinscribe.core.settings import Settings
from clinscribe.generation.schemas import DraftResult, Synopsis
from clinscribe.generation.thresholds import ThresholdTable
from clinscribe.generation.workflow import DraftingWorkflow
from clinscribe.retrieval.dense import DenseSearch
from clinscribe.retrieval.embedder import get_embedder
from clinscribe.retrieval.hybrid import HybridRetriever
from clinscribe.retrieval.keyword import BM25Keyword
from clinscribe.retrieval.rerank import LocalReranker
from clinscribe.review.decisions import ReviewService
from clinscribe.verification.gate import Verifier


class NotConfigured(ValueError):
    """A setting the service cannot start without is missing; the message says which."""


def build_service(
    settings: Settings, model: str | None = None, log: Callable[[str], None] = print
) -> FastAPI:
    model = model or settings.api_draft_model
    if not settings.api_secret:
        raise NotConfigured("Set CLINSCRIBE_API_SECRET (32 or more random characters).")
    if not settings.api_users and not settings.demo_mode:
        raise NotConfigured("No users: make one with `clinscribe api-user NAME --roles ...`.")
    if model not in ("haiku", "sonnet"):
        raise NotConfigured("the drafting model must be haiku or sonnet")
    # every query the service makes runs as the restricted role
    factory = make_session_factory(role=settings.api_db_role or None)
    drafter = None
    verifier = Verifier(None)
    has_key = (
        settings.anthropic_api_key if settings.llm_provider == "anthropic"
        else settings.bedrock_api_key
    )  # fmt: skip
    if has_key:
        provider, models = provider_and_models(settings)
        llm = CachingProvider(provider, factory)
        verifier = Verifier(llm, replace(models["haiku"], max_tokens=500))
        embedder = get_embedder(settings)
        keyword_leg = BM25Keyword(factory)
        # The reranker is the largest thing in memory. A host with little memory can
        # switch it off; search is then a little less exact (measured: 0.42 to 0.37).
        reranker = (
            LocalReranker(settings.local_rerank_model, settings.model_cache_dir)
            if settings.api_rerank else None
        )  # fmt: skip
        flow = DraftingWorkflow(
            retriever=HybridRetriever(
                factory, keyword_leg, DenseSearch(factory, embedder), reranker=reranker
            ),
            provider=llm, model=models[model], verifier=verifier, embedder=embedder,
            retrieval_config={"keyword": keyword_leg.name, "embedding_model": embedder.model,
                              "provider": settings.llm_provider},
            threshold_table=ThresholdTable(factory),
        )  # fmt: skip
        one_at_a_time = threading.Lock()  # a workflow object keeps one draft's running cost

        def drafter(synopsis: Synopsis, actor: str) -> DraftResult:
            with one_at_a_time:
                return flow.run(
                    synopsis, max_cost_usd=settings.api_max_cost_usd, save_to=factory, actor=actor
                )
    else:
        log(
            f"No key for {settings.llm_provider}: existing drafts can be reviewed, "
            "new ones cannot be made."
        )
    if settings.demo_mode:
        log(
            f"Demo mode: guests may draft, up to {settings.demo_drafts_per_visitor} each and "
            f"${settings.demo_daily_usd:.2f} a day in total."
        )
    return create_app(
        factory, secret=settings.api_secret, users=settings.api_users, drafter=drafter,
        review=ReviewService(factory, verifier), token_minutes=settings.api_token_minutes,
        demo=Demo(settings.demo_daily_usd, settings.demo_drafts_per_visitor)
        if settings.demo_mode else None,
    )  # fmt: skip
