"""Command line: `clinscribe ingest`, `clinscribe stats`."""

from datetime import date, datetime

import typer
from sqlalchemy import func, select

from clinscribe.core.db import make_session_factory
from clinscribe.core.models import IngestRun, Passage, PassageFact, Quarantine, RawStudy, Trial
from clinscribe.core.settings import get_settings
from clinscribe.ingestion.client import RegistryClient
from clinscribe.ingestion.sync import rebuild_derived, sync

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
