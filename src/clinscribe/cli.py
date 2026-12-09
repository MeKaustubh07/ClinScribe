"""Command line: `clinscribe ingest`, `clinscribe stats`."""

from datetime import date, datetime

import typer
from sqlalchemy import func, select

from clinscribe.core.db import make_session_factory
from clinscribe.core.models import IngestRun, Passage, PassageFact, Quarantine, RawStudy, Trial
from clinscribe.core.settings import get_settings
from clinscribe.ingestion.client import RegistryClient
from clinscribe.ingestion.sync import rebuild_derived, sync
from clinscribe.retrieval.embedder import embed_corpus, get_embedder

app = typer.Typer(no_args_is_help=True, help="ClinScribe. Not for clinical use.")


@app.command()
def ingest(
    since: str = typer.Option(None, help="Only records updated on or after YYYY-MM-DD."),
    page_size: int = typer.Option(None, help="Records per request (max 1000)."),
) -> None:
    """Fetch heart-failure Phase 2/3 trials from ClinicalTrials.gov and parse their criteria."""
    settings = get_settings()
    client = RegistryClient(
        settings.registry_base_url,
        user_agent=settings.registry_user_agent,
        min_interval=settings.registry_min_interval,
        max_retries=settings.registry_max_retries,
        timeout=settings.registry_timeout,
    )
    since_date: date | None = datetime.strptime(since, "%Y-%m-%d").date() if since else None
    report = sync(
        make_session_factory(),
        client,
        since=since_date,
        page_size=page_size or settings.registry_page_size,
    )
    typer.echo(
        f"run {report.run_id} {report.status}{' (resumed)' if report.resumed else ''}: "
        f"expected {report.expected}, seen {report.seen} | new {report.new}, "
        f"updated {report.updated}, unchanged {report.unchanged}, "
        f"quarantined {report.quarantined}"
    )
    if report.status != "completed":
        raise typer.Exit(code=1)


@app.command()
def rebuild() -> None:
    """Re-parse the stored raw records (after a parser change). Makes no network calls."""
    typer.echo(f"rebuilt {rebuild_derived(make_session_factory())} trials")


@app.command()
def embed() -> None:
    """Compute embeddings for every passage that does not have one yet (safe to re-run)."""
    embedder = get_embedder(get_settings())
    typer.echo(f"embedding with {embedder.model} ...")

    def progress(done: int, total: int) -> None:
        if done == total or done % 1280 == 0:
            typer.echo(f"  {done}/{total}")

    count = embed_corpus(make_session_factory(), embedder, progress=progress)
    typer.echo(f"embedded {count} passages")


@app.command("eval-retrieval")
def eval_retrieval(
    mode: str = typer.Option("hybrid", help="hybrid, keyword or dense"),
    keyword: str = typer.Option("bm25", help="bm25 or pg"),
    n: int = typer.Option(200, help="number of target trials"),
    family_exclusion: bool = typer.Option(True, help="also remove the target's sister trials"),
    rerank: bool = typer.Option(False, help="re-order the fused list with the local reranker"),
    rerank_model: str = typer.Option("", help="override the reranker model"),
    rerank_pool: int = typer.Option(50, help="how many candidates the reranker reads"),
) -> None:
    """Measure retrieval with automatic labels and record the run in the registry."""
    import json

    from clinscribe.evaluation.silver import run_silver_eval
    from clinscribe.retrieval.dense import DenseSearch
    from clinscribe.retrieval.hybrid import HybridRetriever
    from clinscribe.retrieval.keyword import BM25Keyword, PostgresKeyword

    factory = make_session_factory()
    keyword_leg = None
    if mode != "dense":
        keyword_leg = BM25Keyword(factory) if keyword == "bm25" else PostgresKeyword(factory)
    embedder = get_embedder(get_settings()) if mode != "keyword" else None
    dense_leg = DenseSearch(factory, embedder) if embedder else None
    reranker = None
    if rerank:
        from clinscribe.retrieval.rerank import LocalReranker

        settings = get_settings()
        reranker = LocalReranker(
            rerank_model or settings.local_rerank_model, settings.model_cache_dir
        )
    result = run_silver_eval(
        factory,
        HybridRetriever(
            factory, keyword_leg, dense_leg, reranker=reranker, rerank_pool=rerank_pool
        ),
        mode=mode,  # type: ignore[arg-type]
        keyword_name=keyword_leg.name if keyword_leg else None,
        embedding_model=embedder.model if embedder else None,
        n=n,
        exclude_family=family_exclusion,
    )
    typer.echo(json.dumps({k: result[k] for k in ("run_id", "metrics", "latency_ms")}, indent=1))


@app.command()
def draft(
    synopsis: str = typer.Option(..., help="path to a trial description (JSON)"),
    model: str = typer.Option("haiku", help="haiku or sonnet"),
    provider: str = typer.Option("bedrock", help="bedrock, or fake (no account, no cost)"),
    max_cost: float = typer.Option(0.50, help="stop making model calls after this many dollars"),
    rerank: bool = typer.Option(True, help="use the local reranker and its score floor"),
    cache: bool = typer.Option(True, help="reuse stored answers for identical requests"),
    save: bool = typer.Option(True, help="store the draft in the database"),
    show_evidence: bool = typer.Option(False, help="also print the passages behind each topic"),
) -> None:
    """Draft the eligibility section for a trial description, every criterion cited."""
    import json
    from pathlib import Path

    from clinscribe.core.llm import BedrockProvider, CachingProvider, LLMProvider, ModelConfig
    from clinscribe.generation.fake import copying_provider
    from clinscribe.generation.workflow import DraftingWorkflow
    from clinscribe.retrieval.dense import DenseSearch
    from clinscribe.retrieval.hybrid import HybridRetriever
    from clinscribe.retrieval.keyword import BM25Keyword
    from clinscribe.retrieval.rerank import LocalReranker

    settings = get_settings()
    factory = make_session_factory()
    if model not in ("haiku", "sonnet"):
        raise typer.BadParameter("model must be haiku or sonnet")
    prices = settings.haiku_prices if model == "haiku" else settings.sonnet_prices
    model_config = ModelConfig(
        name=model,
        model_id=settings.haiku_model_id if model == "haiku" else settings.sonnet_model_id,
        input_usd_per_million=prices[0],
        output_usd_per_million=prices[1],
    )
    llm: LLMProvider
    if provider == "fake":
        llm = copying_provider()
    else:
        llm = BedrockProvider(settings.aws_region, settings.bedrock_api_key)
        if cache:
            llm = CachingProvider(llm, factory)

    embedder = get_embedder(settings)
    keyword_leg = BM25Keyword(factory)
    reranker = (
        LocalReranker(settings.local_rerank_model, settings.model_cache_dir) if rerank else None
    )
    workflow = DraftingWorkflow(
        retriever=HybridRetriever(
            factory, keyword_leg, DenseSearch(factory, embedder), reranker=reranker
        ),
        provider=llm,
        model=model_config,
        retrieval_config={
            "keyword": keyword_leg.name, "embedding_model": embedder.model, "provider": provider,
        },
    )  # fmt: skip
    result = workflow.run(
        json.loads(Path(synopsis).read_text()),
        max_cost_usd=max_cost,
        save_to=factory if save else None,
    )
    typer.echo(result.markdown())
    if show_evidence:
        for facet, passages in result.evidence.items():
            typer.echo(f"\n[{facet}]")
            for p in passages:
                typer.echo(
                    f"  {p.passage_id} (x{p.support_count}) {' '.join(p.text.split())[:140]}"
                )
    for item in result.rejected:
        typer.echo(f"removed: [{item.facet}] {item.text[:100]} -- {item.reason}", err=True)
    typer.echo(
        f"\n{len(result.claims)} criteria; {result.model_calls} model calls "
        f"({result.cached_calls} from cache); {result.input_tokens} tokens in, "
        f"{result.output_tokens} out; ${result.cost_usd:.4f}; "
        f"{result.latency_ms / 1000:.1f} s; draft id {result.draft_id}",
        err=True,
    )
    if result.status == "refused":
        raise typer.Exit(code=2)


@app.command("compare-runs")
def compare_runs(run_a: int, run_b: int) -> None:
    """Paired difference (A minus B) per metric, with a 95% interval, over shared trials.

    Paired means each trial is compared with itself under the two configurations,
    which removes the trial-to-trial variation and makes small differences visible.
    An interval that excludes zero is a real difference.
    """
    from sqlalchemy import text

    from clinscribe.evaluation.stats import bootstrap_ci, mean

    with make_session_factory()() as s:
        rows = s.execute(
            text(
                "SELECT eval_run_id, item_id, metrics FROM eval_item WHERE eval_run_id IN (:a, :b)"
            ),
            {"a": run_a, "b": run_b},
        ).all()
    by_run: dict[int, dict[str, dict]] = {run_a: {}, run_b: {}}
    for run_id, item_id, metrics in rows:
        by_run[run_id][item_id] = metrics
    shared = sorted(set(by_run[run_a]) & set(by_run[run_b]))
    typer.echo(f"run {run_a} minus run {run_b}, {len(shared)} shared trials")
    for metric in ("concept@10", "concept@50", "exact@10", "exact@50"):
        differences = [by_run[run_a][i][metric] - by_run[run_b][i][metric] for i in shared]
        low, high = bootstrap_ci(differences)
        verdict = "real" if low > 0 or high < 0 else "within noise"
        typer.echo(f"  {metric:11} {mean(differences):+.4f}  [{low:+.4f}, {high:+.4f}]  {verdict}")


@app.command()
def stats() -> None:
    """Print corpus coverage and parse quality (the first numbers in the evaluation report)."""
    with make_session_factory()() as s:
        count = lambda stmt: s.scalar(stmt) or 0  # noqa: E731
        trials = count(select(func.count()).select_from(Trial))
        current = Passage.is_current.is_(True)
        both_kinds = count(
            select(func.count()).select_from(
                select(Passage.nct_id)
                .where(current)
                .group_by(Passage.nct_id)
                .having(func.count(func.distinct(Passage.kind)) == 2)
                .subquery()
            )
        )
        clean = count(
            select(func.count())
            .select_from(Trial)
            .where(
                Trial.has_inclusion_heading, Trial.has_exclusion_heading,
                Trial.parse_used_fallback.is_(False),
            )
        )  # fmt: skip
        passages = count(select(func.count()).select_from(Passage).where(current))
        with_fact = count(
            select(func.count(func.distinct(PassageFact.passage_id)))
            .join(Passage, (Passage.id == PassageFact.passage_id)
                  & (Passage.raw_hash == PassageFact.raw_hash))
            .where(current)
        )  # fmt: skip
        last = s.scalars(select(IngestRun).order_by(IngestRun.id.desc()).limit(1)).first()
        pct = lambda part: f"{100 * part / trials:.1f}%" if trials else "n/a"  # noqa: E731
        typer.echo(f"registry data timestamp   {last.data_timestamp if last else 'n/a'}")
        typer.echo(f"trials                    {trials}")
        typer.echo(f"raw versions stored       {count(select(func.count()).select_from(RawStudy))}")
        typer.echo(
            f"quarantined               {count(select(func.count()).select_from(Quarantine))}"
        )
        typer.echo(
            "heart failure is a named condition  "
            f"{count(select(func.count()).select_from(Trial).where(Trial.is_target_indication))}"
        )
        typer.echo(
            "protocol document attached          "
            f"{count(select(func.count()).select_from(Trial).where(Trial.has_protocol_doc))}"
        )
        typer.echo(
            f"families                  {count(select(func.count(func.distinct(Trial.family_id))))}"
        )
        typer.echo(f"both headings, no fallback {clean} ({pct(clean)})")
        typer.echo(f"inclusion AND exclusion passages {both_kinds} ({pct(both_kinds)})")
        typer.echo(f"passages (current)        {passages}")
        typer.echo(f"passages with >=1 fact    {with_fact}")
