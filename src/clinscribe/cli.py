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
    synopsis: str = typer.Option("", help="path to a trial description (JSON)"),
    trial: str = typer.Option(
        "",
        help="or: an NCT ID in the library. Its description is built from the registry "
        "record, and the trial and its family are removed from the search.",
    ),
    model: str = typer.Option("haiku", help="haiku or sonnet"),
    provider: str = typer.Option("bedrock", help="bedrock, or fake (no account, no cost)"),
    max_cost: float = typer.Option(0.50, help="stop making model calls after this many dollars"),
    rerank: bool = typer.Option(True, help="use the local reranker and its score floor"),
    cache: bool = typer.Option(True, help="reuse stored answers for identical requests"),
    verify: bool = typer.Option(True, help="check every criterion against what it cites"),
    setup: str = typer.Option(
        "gated",
        help="gated (search + checks, the full workflow), retrieval (search, no checks), "
        "or bare (the model alone: no search, no citations)",
    ),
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
    from clinscribe.verification.gate import Verifier

    settings = get_settings()
    factory = make_session_factory()
    if setup not in ("gated", "retrieval", "bare"):
        raise typer.BadParameter("setup must be gated, retrieval or bare")
    verify = verify and setup == "gated"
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
        # The second opinion always comes from the small model, whichever model drafts:
        # it is cheap, and when the larger model drafts it is a different model.
        verifier=Verifier(
            llm if provider != "fake" else None,
            ModelConfig("haiku", settings.haiku_model_id, *settings.haiku_prices, max_tokens=300),
        )
        if verify
        else None,
        embedder=embedder,
        retrieval_config={
            "keyword": keyword_leg.name, "embedding_model": embedder.model, "provider": provider,
        },
    )  # fmt: skip
    filters = None
    if bool(synopsis) == bool(trial):
        raise typer.BadParameter("give exactly one of --synopsis and --trial")
    if trial:
        from clinscribe.evaluation.synopsis import synopsis_from_record
        from clinscribe.retrieval.types import RetrievalFilters

        with factory() as session:
            row = session.get(Trial, trial)
            if row is None:
                raise typer.BadParameter(f"{trial} is not in the library")
            raw = session.get(RawStudy, (trial, row.current_hash))
            if raw is None:
                raise typer.BadParameter(f"no stored record for {trial}")
        description = synopsis_from_record(raw.payload)
        payload = description.model_dump()
        filters = RetrievalFilters(
            phases=(description.phase,),
            exclude_nct_ids=frozenset({trial}),
            exclude_family_ids=frozenset({row.family_id}),
        )
    else:
        payload = json.loads(Path(synopsis).read_text())
    if setup == "bare":
        from dataclasses import replace

        from clinscribe.generation import baseline
        from clinscribe.generation.workflow import _save

        bare_model = replace(model_config, max_tokens=4000)  # the whole section in one answer
        result = baseline.draft_bare(llm, bare_model, payload, max_cost_usd=max_cost)
        if save and result.model_calls:
            result.draft_id = _save(factory, payload, baseline.run_config(bare_model), result)
    else:
        result = workflow.run(
            payload, filters, max_cost_usd=max_cost, save_to=factory if save else None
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
    for claim in result.unsupported:
        typer.echo(
            f"unsupported: [{claim.facet}] {claim.text[:100]} -- {'; '.join(claim.reasons)[:200]}",
            err=True,
        )
    verdicts = [c.verdict for c in result.claims]
    if verify:
        typer.echo(
            f"\nverdicts: {verdicts.count('supported')} supported, "
            f"{verdicts.count('uncertain')} to check, {len(result.unsupported)} removed",
            err=True,
        )
    typer.echo(
        f"\n{len(result.claims)} criteria; {result.model_calls} model calls "
        f"({result.cached_calls} from cache); {result.input_tokens} tokens in, "
        f"{result.output_tokens} out; ${result.cost_usd:.4f}; "
        f"{result.latency_ms / 1000:.1f} s; draft id {result.draft_id}",
        err=True,
    )
    if result.status == "refused":
        raise typer.Exit(code=2)


@app.command("eval-drafts")
def eval_drafts(
    n: int = typer.Option(30, help="test trials"),
    models: str = typer.Option("haiku,sonnet", help="drafting models, comma-separated"),
    max_cost: float = typer.Option(15.0, help="stop starting new trials after this many dollars"),
    seed: str = typer.Option("threeway-v1"),
    threshold_rows: int = typer.Option(
        0, help="rows per measurement in the threshold table; 0 = search passages only"
    ),
) -> None:
    """Draft each test trial three ways (model alone, with search, with search and
    checks) on the same model, and score all three with the same ruler."""
    import json

    from clinscribe.core.llm import BedrockProvider, CachingProvider, ModelConfig
    from clinscribe.evaluation.compare import run_comparison
    from clinscribe.generation.thresholds import ThresholdTable
    from clinscribe.retrieval.dense import DenseSearch
    from clinscribe.retrieval.hybrid import HybridRetriever
    from clinscribe.retrieval.keyword import BM25Keyword
    from clinscribe.retrieval.rerank import LocalReranker

    settings = get_settings()
    factory = make_session_factory()
    table = {
        "haiku": ModelConfig("haiku", settings.haiku_model_id, *settings.haiku_prices),
        "sonnet": ModelConfig("sonnet", settings.sonnet_model_id, *settings.sonnet_prices),
    }
    chosen = [table[name.strip()] for name in models.split(",")]
    provider = CachingProvider(
        BedrockProvider(settings.aws_region, settings.bedrock_api_key), factory
    )
    embedder = get_embedder(settings)
    keyword_leg = BM25Keyword(factory)
    retriever = HybridRetriever(
        factory, keyword_leg, DenseSearch(factory, embedder),
        reranker=LocalReranker(settings.local_rerank_model, settings.model_cache_dir),
    )  # fmt: skip
    result = run_comparison(
        factory, retriever, provider, chosen,
        ModelConfig("haiku", settings.haiku_model_id, *settings.haiku_prices, max_tokens=500),
        embedder, n=n, seed=seed, max_cost_usd=max_cost,
        retrieval_config={"keyword": keyword_leg.name, "embedding_model": embedder.model},
        threshold_table=ThresholdTable(factory, per_group=threshold_rows)
        if threshold_rows else None,
        log=lambda line: typer.echo(line, err=True),
    )  # fmt: skip
    typer.echo(json.dumps(result, indent=1))


@app.command("diagnose-drafts")
def diagnose_drafts(run: int = typer.Argument(..., help="id of a draft_compare run")) -> None:
    """For a finished comparison: where the real trial's thresholds were lost, and where
    each draft's thresholds came from. Uses no model."""
    import json

    from clinscribe.evaluation.diagnose import diagnose
    from clinscribe.retrieval.dense import DenseSearch
    from clinscribe.retrieval.hybrid import HybridRetriever
    from clinscribe.retrieval.keyword import BM25Keyword
    from clinscribe.retrieval.rerank import LocalReranker

    settings = get_settings()
    factory = make_session_factory()
    retriever = HybridRetriever(
        factory, BM25Keyword(factory), DenseSearch(factory, get_embedder(settings)),
        reranker=LocalReranker(settings.local_rerank_model, settings.model_cache_dir),
    )  # fmt: skip
    result = diagnose(factory, retriever, run, log=lambda line: typer.echo(line, err=True))
    typer.echo(json.dumps(result, indent=1))


@app.command("eval-coverage")
def eval_coverage(
    n: int = typer.Option(40, help="trials"),
    seed: str = typer.Option("coverage-tune"),
    skip_run: int = typer.Option(None, help="leave out the trials of this comparison run"),
    tables: str = typer.Option("", help="threshold-table sizes to add, e.g. 3,5,8"),
    contexts: str = typer.Option("none,indication"),
    ks: str = typer.Option("8,16"),
) -> None:
    """How many of the real trial's thresholds reach the drafter, for several ways of
    searching. Uses no model."""
    import json

    from clinscribe.evaluation.diagnose import evidence_coverage
    from clinscribe.retrieval.dense import DenseSearch
    from clinscribe.retrieval.hybrid import HybridRetriever
    from clinscribe.retrieval.keyword import BM25Keyword
    from clinscribe.retrieval.rerank import LocalReranker

    settings = get_settings()
    factory = make_session_factory()
    retriever = HybridRetriever(
        factory, BM25Keyword(factory), DenseSearch(factory, get_embedder(settings)),
        reranker=LocalReranker(settings.local_rerank_model, settings.model_cache_dir),
    )  # fmt: skip
    result = evidence_coverage(
        factory, retriever, n=n, seed=seed, skip_run=skip_run,
        ks=tuple(int(k) for k in ks.split(",")), contexts=tuple(contexts.split(",")),
        table_sizes=tuple(int(t) for t in tables.split(",") if t),
        log=lambda line: typer.echo(line, err=True),
    )  # fmt: skip
    typer.echo(json.dumps(result, indent=1))


@app.command("mismatches")
def mismatches(draft: int = typer.Option(None, help="only this draft")) -> None:
    """Claims whose threshold runs the opposite way to their source, not yet reviewed."""
    from clinscribe.review.decisions import open_mismatches

    rows = open_mismatches(make_session_factory(), draft)
    for row in rows:
        typer.echo(f"claim {row['claim_id']} (draft {row['draft_id']}, {row['kind']}, "
                   f"{row['facet']}): {row['generated_text']}")  # fmt: skip
        for m in row["mismatches"]:
            typer.echo(f"    draft says   {m['generated']}")
            typer.echo(f"    source says  {m['source']}  [{m['source_passage_id']}]")
            typer.echo(f"    source text  {' '.join(m['source_text'].split())}")
    typer.echo(f"{len(rows)} awaiting review")


@app.command("review-claim")
def review_claim(
    claim: int = typer.Argument(..., help="claim id, as listed by `mismatches`"),
    decision: str = typer.Option(..., help="accept_generated, accept_source, edit or reject"),
    cause: str = typer.Option(..., help="source_error, model_error, neither or undetermined"),
    reviewer: str = typer.Option(..., help="who decided"),
    final_text: str = typer.Option(None, help="the wording to use, for an edit"),
    note: str = typer.Option(None),
) -> None:
    """Record a reviewer's decision on a claim. Decisions are never changed; a second
    decision on the same claim is added after the first."""
    from clinscribe.review.decisions import record_review

    try:
        review_id = record_review(
            make_session_factory(), claim, decision=decision, cause=cause, reviewer=reviewer,
            final_text=final_text, note=note,
        )  # fmt: skip
    except ValueError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(code=2) from error
    typer.echo(f"recorded as review {review_id}")


audit_app = typer.Typer(no_args_is_help=True, help="The audit trail.")
app.add_typer(audit_app, name="audit")


@audit_app.command("verify")
def audit_verify() -> None:
    """Recompute the hash chain. Exit code 1 if any event has been changed or removed."""
    from clinscribe.review import audit

    result = audit.verify(make_session_factory())
    if result.ok:
        typer.echo(f"ok: {result.events} events, head {result.head}")
        return
    typer.echo(
        f"BROKEN at event {result.broken_at}: {result.problem} "
        f"({result.events} earlier events check out)",
        err=True,
    )
    raise typer.Exit(code=1)


@audit_app.command("show")
def audit_show(
    draft: int = typer.Option(None, help="only this draft"),
    limit: int = typer.Option(50, help="the newest N events"),
) -> None:
    """List events, oldest first."""
    from clinscribe.review import views

    with make_session_factory()() as session:
        for e in views.events(session, draft, limit):
            what = f" claim {e['claim_id']}" if e["claim_id"] else ""
            why = f" ({e['reason']})" if e["reason"] else ""
            typer.echo(f"{e['seq']:>5}  {e['occurred_at'][:19]}  {e['actor']:<14} "
                       f"{e['action']:<15} draft {e['draft_id']}{what}{why}  {e['row_hash'][:12]}")  # fmt: skip


@app.command("api-user")
def api_user(
    name: str = typer.Argument(..., help="the name that will appear on audit events"),
    roles: str = typer.Option(..., help="comma-separated: author, reviewer, auditor"),
) -> None:
    """Make a user for the API. Asks for a password and prints the line to put in .env;
    the password itself is stored nowhere."""
    import json

    from clinscribe.api.auth import GUEST_PREFIX, ROLES, hash_password

    chosen = [role.strip() for role in roles.split(",") if role.strip()]
    unknown = [role for role in chosen if role not in ROLES]
    if unknown or not chosen:
        raise typer.BadParameter(f"roles must be from {ROLES}")
    if name.startswith(GUEST_PREFIX):
        raise typer.BadParameter(f"a name must not start with {GUEST_PREFIX!r}")
    password = typer.prompt("Password", hide_input=True, confirmation_prompt=True)
    if len(password) < 10:
        raise typer.BadParameter("use at least 10 characters")
    users = dict(get_settings().api_users)
    users[name] = {"roles": chosen, "password_hash": hash_password(password)}
    typer.echo("Put this line in .env (replacing any existing CLINSCRIBE_API_USERS line):")
    typer.echo(f"CLINSCRIBE_API_USERS='{json.dumps(users)}'")


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1"),
    port: int = typer.Option(8000),
    model: str = typer.Option("haiku", help="drafting model: haiku or sonnet"),
) -> None:
    """Run the API. Needs CLINSCRIBE_API_SECRET and at least one user in .env."""
    import threading
    from dataclasses import replace

    import uvicorn

    from clinscribe.api.app import Demo, create_app
    from clinscribe.core.llm import CachingProvider, provider_and_models
    from clinscribe.generation.schemas import DraftResult, Synopsis
    from clinscribe.generation.thresholds import ThresholdTable
    from clinscribe.generation.workflow import DraftingWorkflow
    from clinscribe.retrieval.dense import DenseSearch
    from clinscribe.retrieval.hybrid import HybridRetriever
    from clinscribe.retrieval.keyword import BM25Keyword
    from clinscribe.retrieval.rerank import LocalReranker
    from clinscribe.review.decisions import ReviewService
    from clinscribe.verification.gate import Verifier

    settings = get_settings()
    if not settings.api_secret:
        typer.echo("Set CLINSCRIBE_API_SECRET in .env (32 or more random characters).", err=True)
        raise typer.Exit(code=2)
    if not settings.api_users and not settings.demo_mode:
        typer.echo("No users: make one with `clinscribe api-user NAME --roles ...`.", err=True)
        raise typer.Exit(code=2)
    if model not in ("haiku", "sonnet"):
        raise typer.BadParameter("model must be haiku or sonnet")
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
        drafting_model = models[model]
        flow = DraftingWorkflow(
            retriever=HybridRetriever(
                factory, keyword_leg, DenseSearch(factory, embedder),
                reranker=LocalReranker(settings.local_rerank_model, settings.model_cache_dir),
            ),
            provider=llm, model=drafting_model, verifier=verifier, embedder=embedder,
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
        typer.echo(
            f"No key for {settings.llm_provider}: existing drafts can be reviewed, "
            "new ones cannot be made.", err=True,
        )  # fmt: skip
    api = create_app(
        factory, secret=settings.api_secret, users=settings.api_users, drafter=drafter,
        review=ReviewService(factory, verifier), token_minutes=settings.api_token_minutes,
        demo=Demo(settings.demo_daily_usd, settings.demo_drafts_per_visitor)
        if settings.demo_mode else None,
    )  # fmt: skip
    if settings.demo_mode:
        typer.echo(
            f"Demo mode: guests may draft, up to {settings.demo_drafts_per_visitor} each and "
            f"${settings.demo_daily_usd:.2f} a day in total.", err=True,
        )  # fmt: skip
    uvicorn.run(api, host=host, port=port)


@app.command("demo-examples")
def demo_examples(
    model: str = typer.Option("sonnet", help="drafting model: haiku or sonnet"),
    max_cost: float = typer.Option(0.60, help="spending stop for each example"),
) -> None:
    """Draft the trial descriptions in examples/ as the user "example". Guests of a demo
    server can read these drafts when the day's budget for new ones is used up."""
    import json
    from dataclasses import replace
    from pathlib import Path

    from clinscribe.core.llm import CachingProvider, provider_and_models
    from clinscribe.generation.thresholds import ThresholdTable
    from clinscribe.generation.workflow import DraftingWorkflow
    from clinscribe.retrieval.dense import DenseSearch
    from clinscribe.retrieval.hybrid import HybridRetriever
    from clinscribe.retrieval.keyword import BM25Keyword
    from clinscribe.retrieval.rerank import LocalReranker
    from clinscribe.verification.gate import Verifier

    settings = get_settings()
    if model not in ("haiku", "sonnet"):
        raise typer.BadParameter("model must be haiku or sonnet")
    factory = make_session_factory()
    provider, models = provider_and_models(settings)
    llm = CachingProvider(provider, factory)
    embedder = get_embedder(settings)
    keyword_leg = BM25Keyword(factory)
    small = replace(models["haiku"], max_tokens=500)
    flow = DraftingWorkflow(
        retriever=HybridRetriever(
            factory, keyword_leg, DenseSearch(factory, embedder),
            reranker=LocalReranker(settings.local_rerank_model, settings.model_cache_dir),
        ),
        provider=llm,
        model=models[model], verifier=Verifier(llm, small), embedder=embedder,
        retrieval_config={"keyword": keyword_leg.name, "embedding_model": embedder.model,
                          "provider": settings.llm_provider},
        threshold_table=ThresholdTable(factory),
    )  # fmt: skip
    for path in sorted(Path("examples").glob("*.json")):
        if path.name.startswith("outside"):
            continue  # that one exists to show a refusal
        result = flow.run(
            json.loads(path.read_text()), max_cost_usd=max_cost, save_to=factory, actor="example"
        )
        typer.echo(f"{path.name}: draft {result.draft_id}, {result.status}, "
                   f"{len(result.claims)} criteria, ${result.cost_usd:.3f}")  # fmt: skip


@app.command("eval-gate")
def eval_gate(
    n: int = typer.Option(200, help="criteria to sample"),
    seed: str = typer.Option("gate-v1"),
    examples: bool = typer.Option(False, help="also print cases the checks got wrong"),
) -> None:
    """Damage real criteria on purpose and count how often the code checks notice."""
    import json
    from datetime import UTC, datetime

    from clinscribe.evaluation import perturb
    from clinscribe.evaluation.registry import corpus_version, record_run

    factory = make_session_factory()
    started = datetime.now(UTC)
    result = perturb.run(factory, n, seed)
    typer.echo(f"{'case':<11}{'n':>5}{'rejected':>10}{'flagged':>9}{'passed':>8}")
    for kind, row in result["table"].items():
        total = sum(row.values())
        typer.echo(
            f"{kind:<11}{total:>5}{row['rejected']:>10}{row['flagged']:>9}{row['passed']:>8}"
        )
    if examples:
        typer.echo(json.dumps(result["examples"], indent=1, ensure_ascii=False))
    run_id = record_run(
        factory, kind="gate_perturbation",
        config={"task": "gate_perturbation", "n": n, "seed": seed, "checks": "code_only"},
        dataset_version=corpus_version(factory), split="dev",
        metrics=result["table"], items={}, started_at=started,
    )  # fmt: skip
    typer.echo(f"run {run_id}")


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
