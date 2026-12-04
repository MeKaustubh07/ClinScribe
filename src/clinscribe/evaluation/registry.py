"""The run registry: every evaluation number can be traced to exactly what produced it.

A configuration is named by the hash of its contents. Two runs with the same
config hash, dataset version and code version are the same experiment.
"""

import subprocess
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from clinscribe.core.hashing import content_hash
from clinscribe.core.models import EvalItem, EvalRun, RunConfig


def git_sha() -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, timeout=5
        )
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


def corpus_version(session_factory: sessionmaker[Session]) -> str:
    """A fingerprint of the corpus: the current version hash of every trial."""
    with session_factory() as session:
        rows = session.execute(text("SELECT nct_id, current_hash FROM trial ORDER BY nct_id")).all()
    return content_hash([[row.nct_id, row.current_hash] for row in rows])


def record_run(
    session_factory: sessionmaker[Session],
    *,
    kind: str,
    config: dict[str, Any],
    dataset_version: str,
    split: str,
    metrics: dict[str, Any],
    items: dict[str, dict[str, Any]],
    started_at: datetime,
    latency_p50_ms: float | None = None,
    latency_p95_ms: float | None = None,
    cost_usd: float | None = None,
) -> int:
    """Store one finished run with its per-item results. Returns the run ID."""
    config_hash = content_hash(config)
    with session_factory.begin() as session:
        if session.get(RunConfig, config_hash) is None:
            session.add(RunConfig(config_hash=config_hash, config=config))
            session.flush()
        run = EvalRun(
            config_hash=config_hash, kind=kind, dataset_version=dataset_version, split=split,
            git_sha=git_sha(), started_at=started_at, finished_at=datetime.now(UTC),
            metrics=metrics, cost_usd=cost_usd,
            latency_p50_ms=latency_p50_ms, latency_p95_ms=latency_p95_ms,
        )  # fmt: skip
        session.add(run)
        session.flush()
        session.add_all(
            EvalItem(eval_run_id=run.id, item_id=item_id, metrics=item_metrics)
            for item_id, item_metrics in items.items()
        )
        return run.id
