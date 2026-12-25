"""Background offline replanning sweep for Seria (P3).

Runs as an independent async clock inside FastAPI's lifespan (sibling to
`scheduler-clock`, keeping `scheduler_service.py` completely untouched):
1. Scans only Spaces with non-empty `dirty_flags_json` whose `last_activity_at`
   is older than the active grace window (`DEFAULT_ACTIVE_GRACE_MINUTES = 5`).
2. Acquires a PostgreSQL transaction-scoped advisory lock per Space
   (`pg_try_advisory_xact_lock`) so multi-worker deployments never replan the
   same Space twice concurrently.
3. Delegates each Space to `seria_service.run_offline_replan_for_space`, which
   runs the zero-LLM `precheck.py` gate first so idle/unchanged Spaces spend
   zero LLM tokens.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import text

from core.config import settings
from core.database import AsyncSessionLocal
from seria import list_dirty_candidate_spaces
from seria.types import DEFAULT_ACTIVE_GRACE_MINUTES, DEFAULT_OFFLINE_DAILY_CAP
from services import seria_service

logger = logging.getLogger(__name__)


@dataclass
class OfflineSweepSummary:
    scanned: int = 0
    locked_skipped: int = 0
    no_op: int = 0
    expanded: int = 0
    replanned: int = 0
    proposed: int = 0
    errors: int = 0
    outcomes: list[seria_service.OfflineReplanOutcome] = field(default_factory=list)


async def run_once(
    *,
    batch_size: int | None = None,
    now: datetime | None = None,
    active_grace_minutes: int = DEFAULT_ACTIVE_GRACE_MINUTES,
    daily_cap: int = DEFAULT_OFFLINE_DAILY_CAP,
) -> OfflineSweepSummary:
    """Scan dirty idle Spaces once and run precheck -> NO_OP / EXPAND / REPLAN."""
    ts = now or datetime.now(UTC)
    limit = batch_size if batch_size is not None else settings.seria_offline_replan_batch_size
    summary = OfflineSweepSummary()

    async with AsyncSessionLocal() as scan_db:
        candidates = await list_dirty_candidate_spaces(
            scan_db,
            now=ts,
            grace_minutes=active_grace_minutes,
            limit=limit,
        )

    for space_id, user_id in candidates:
        summary.scanned += 1
        try:
            async with AsyncSessionLocal() as db:
                lock_key = f"seria_offline_replan:{space_id}"
                got_lock = (
                    await db.execute(
                        text("SELECT pg_try_advisory_xact_lock(hashtext(:key))"),
                        {"key": lock_key},
                    )
                ).scalar_one()
                if not got_lock:
                    summary.locked_skipped += 1
                    continue

                outcome = await seria_service.run_offline_replan_for_space(
                    db,
                    space_id=space_id,
                    user_id=user_id,
                    now=ts,
                    active_grace_minutes=active_grace_minutes,
                    daily_cap=daily_cap,
                )
                summary.outcomes.append(outcome)
                if outcome.decision == "NO_OP":
                    summary.no_op += 1
                elif outcome.decision == "EXPAND":
                    summary.expanded += 1
                elif outcome.escalated_to_proposal:
                    summary.proposed += 1
                elif outcome.applied:
                    summary.replanned += 1
                else:
                    summary.no_op += 1
        except Exception:  # noqa: BLE001 — isolate per-space failure
            summary.errors += 1
            logger.warning(
                "seria offline replan failed for space %s",
                space_id,
                exc_info=True,
            )

    return summary


async def run_forever(poll_seconds: float) -> None:
    """Periodic background sweep loop started by `main.py` lifespan."""
    interval = max(10.0, float(poll_seconds))
    while True:
        try:
            summary = await run_once()
            if summary.scanned > 0:
                logger.info(
                    "seria offline sweep: scanned=%d no_op=%d expanded=%d "
                    "replanned=%d proposed=%d locked=%d errors=%d",
                    summary.scanned,
                    summary.no_op,
                    summary.expanded,
                    summary.replanned,
                    summary.proposed,
                    summary.locked_skipped,
                    summary.errors,
                )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.warning("seria offline sweep tick failed", exc_info=True)
        await asyncio.sleep(interval)
