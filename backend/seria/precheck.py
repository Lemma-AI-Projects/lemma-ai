"""Zero-LLM deterministic pre-check gate for offline Seria replanning.

Directly borrows the `coordinator/rules.py` discipline: distinguish `NO_OP`
(evaluated and decided nothing needs to change -> zero LLM tokens spent) from
`EXPAND` (lightweight near-horizon lazy expansion) and `REPLAN` (meaningful
re-sequencing triggered by LAPSE, WEAK blockers, or deadline shifts).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from seria.frontier import rolling_horizon_status
from seria.types import (
    DEFAULT_ACTIVE_GRACE_MINUTES,
    DEFAULT_NEAR_HORIZON_MIN,
    DEFAULT_OFFLINE_DAILY_CAP,
    SeriaState,
)

PrecheckDecisionKind = Literal["NO_OP", "EXPAND", "REPLAN"]


class LearnerStateSignal(BaseModel):
    """Read-only summary signal fed from Learner State (decoupled interface)."""

    lapsed_kp_refs: list[str] = Field(default_factory=list)
    weak_blocker_kp_refs: list[str] = Field(default_factory=list)
    newly_mastered_kp_refs: list[str] = Field(default_factory=list)
    deadline_shifted: bool = False


class PrecheckResult(BaseModel):
    decision: PrecheckDecisionKind
    reason: str
    target_track_ids: list[str] = Field(default_factory=list)
    clear_dirty_flags: bool = False


def evaluate_offline_replan(
    state: SeriaState,
    *,
    signals: LearnerStateSignal | None = None,
    replan_count_today: int = 0,
    now: datetime | None = None,
    active_grace_minutes: int = DEFAULT_ACTIVE_GRACE_MINUTES,
    daily_cap: int = DEFAULT_OFFLINE_DAILY_CAP,
    min_near_horizon: int = DEFAULT_NEAR_HORIZON_MIN,
) -> PrecheckResult:
    """Pure deterministic offline gate — decides NO_OP / EXPAND / REPLAN."""
    ts = now or datetime.now(UTC)
    sig = signals or LearnerStateSignal()

    # 1. Never fight a live user session.
    if state.last_activity_at is not None:
        grace = timedelta(minutes=active_grace_minutes)
        if ts - state.last_activity_at < grace:
            return PrecheckResult(
                decision="NO_OP",
                reason="user_recently_active",
                clear_dirty_flags=False,
            )

    # 2. Daily cost / churn circuit breaker.
    if replan_count_today >= daily_cap:
        return PrecheckResult(
            decision="NO_OP",
            reason="daily_cap_reached",
            clear_dirty_flags=False,
        )

    horizon = rolling_horizon_status(state, min_near=min_near_horizon)
    expand_tracks = [h.track_id for h in horizon if h.needs_expansion]

    has_replan_signal = bool(
        sig.lapsed_kp_refs
        or sig.weak_blocker_kp_refs
        or sig.deadline_shifted
        or "deadline_shifted" in state.dirty_flags
        or "state_decayed" in state.dirty_flags
    )

    # 3. No dirty flags, no learner signals, no horizon gap -> pure NO_OP.
    if not state.dirty_flags and not has_replan_signal and not sig.newly_mastered_kp_refs and not expand_tracks:
        return PrecheckResult(
            decision="NO_OP",
            reason="clean_state",
            clear_dirty_flags=False,
        )

    # 4. High-signal learning state shift -> full incremental REPLAN.
    if has_replan_signal:
        reasons: list[str] = []
        if sig.lapsed_kp_refs:
            reasons.append(f"lapse:{len(sig.lapsed_kp_refs)}")
        if sig.weak_blocker_kp_refs:
            reasons.append(f"weak_blockers:{len(sig.weak_blocker_kp_refs)}")
        if sig.deadline_shifted or "deadline_shifted" in state.dirty_flags:
            reasons.append("deadline_shifted")
        if "state_decayed" in state.dirty_flags:
            reasons.append("state_decayed")
        return PrecheckResult(
            decision="REPLAN",
            reason=",".join(reasons),
            target_track_ids=[
                t.id for t in state.tracks.values() if t.status == "active"
            ],
        )

    # 5. Near-horizon running low with an unexpanded milestone waiting -> EXPAND.
    if expand_tracks:
        return PrecheckResult(
            decision="EXPAND",
            reason="near_horizon_below_threshold",
            target_track_ids=expand_tracks,
        )

    # 6. Newly mastered KPs that overlap upcoming near-horizon chunks -> REPLAN to skip/advance.
    if sig.newly_mastered_kp_refs:
        mastered = set(sig.newly_mastered_kp_refs)
        overlapping_tracks = sorted(
            {
                c.track_id
                for c in state.chunks.values()
                if c.status in ("queued", "ready")
                and not c.is_composite
                and bool(mastered.intersection(c.kp_refs))
            }
        )
        if overlapping_tracks:
            return PrecheckResult(
                decision="REPLAN",
                reason="upcoming_chunks_already_mastered",
                target_track_ids=overlapping_tracks,
            )

    # 7. Dirty flag (e.g. thread_exited) fired, yet near horizon is healthy and
    # no meaningful learning signal arrived -> clear stale flags and NO_OP.
    return PrecheckResult(
        decision="NO_OP",
        reason="near_horizon_sufficient",
        clear_dirty_flags=True,
    )
