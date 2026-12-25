"""Pure deterministic Seria reaction rules over Learner State & Coordinator findings.

Zero LLM, zero DB: maps `(SeriaState, EvidenceReactionSignal, recent_revisions)`
into a checkable `ReactionDirective` (`NO_OP` / `TRIGGER_DETOUR` /
`PROPOSE_SKIP_MASTERED` / `PROPOSE_REVIEW_INSERT`).

Design guardrails (`03-seria-p2-execution-plan.md` P2-Q1 / P2-Q2):
- An isolated mistake (`STRUGGLE` with `incorrect_streak < 2`) or `UNSETTLED`
  always yields `NO_OP` (L0 silence — never harass the learner).
- `LAPSE` or sustained `STRUGGLE` (`incorrect_streak >= 2`) triggers L3
  `TRIGGER_DETOUR` ONLY when an active Leaf Chunk exists, `detour_depth < 2`,
  and the same `kp_ref` is not within its cooldown window (15 min or already
  detoured on the current active Chunk).
- Mastered downstream chunks NEVER auto-skip silently: they always produce an
  L2 `PROPOSE_SKIP_MASTERED` directive (noting `pinned_protected` when pinned).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from seria.detour import detour_depth
from seria.types import (
    MAX_DETOUR_DEPTH,
    RevisionRecord,
    SeriaChunk,
    SeriaState,
)

DEFAULT_DETOUR_COOLDOWN_MINUTES = 15
DEFAULT_STRUGGLE_STREAK_THRESHOLD = 2

CoordinatorFindingKind = Literal[
    "NONE",
    "UNSETTLED",
    "NO_NEXT_STEP",
    "LAPSE",
    "STRUGGLE",
    "NEXT_STEP",
]

ReactionKind = Literal[
    "NO_OP",
    "TRIGGER_DETOUR",
    "PROPOSE_SKIP_MASTERED",
    "PROPOSE_REVIEW_INSERT",
]


class EvidenceReactionSignal(BaseModel):
    """Normalized signal handed from Coordinator / Learner State into Seria."""

    finding: CoordinatorFindingKind
    kp_ref: str | None = None
    item_label: str = ""
    incorrect_streak: int = Field(default=0, ge=0)
    held_kp_refs: list[str] = Field(default_factory=list)
    evidence_refs: list[str] = Field(default_factory=list)


class ReactionDirective(BaseModel):
    """Deterministic output of `evaluate_evidence_reaction`."""

    kind: ReactionKind
    autonomy_level: Literal["L0", "L2", "L3"]
    reason: str
    target_chunk_id: str | None = None
    kp_ref: str | None = None
    pinned_protected: bool = False
    evidence_refs: list[str] = Field(default_factory=list)


def _find_active_leaf(state: SeriaState) -> SeriaChunk | None:
    actives = [
        c
        for c in state.chunks.values()
        if not c.is_composite and c.status == "active"
    ]
    if not actives:
        return None
    # Prefer the deepest active detour leaf if nested, else by order_key.
    actives.sort(
        key=lambda c: (-detour_depth(state.chunks, c.id), c.order_key, c.id)
    )
    return actives[0]


def _in_detour_cooldown(
    state: SeriaState,
    *,
    target_chunk_id: str | None,
    kp_ref: str | None,
    recent_revisions: Sequence[RevisionRecord],
    now: datetime,
    cooldown_minutes: int,
) -> bool:
    """True if a detour for `kp_ref` was already pushed recently or on this chunk."""
    if not kp_ref:
        return False

    kp_tag = f"kp:{kp_ref}"
    # 1. Never push a duplicate detour for the same kp onto the same active chunk.
    if target_chunk_id is not None:
        for chunk in state.chunks.values():
            if chunk.detour_of == target_chunk_id and kp_ref in chunk.kp_refs:
                return True

    # 2. Time-based cooldown across recent detour revisions.
    cutoff = now - timedelta(minutes=cooldown_minutes)
    for rev in recent_revisions:
        if rev.trigger_kind != "detour":
            continue
        if rev.undone_by_revision is not None:
            # User explicitly undid this detour — still respect cooldown so we
            # don't immediately re-push the very thing they just dismissed!
            if rev.created_at >= cutoff and kp_tag in rev.evidence_refs:
                return True
            continue
        if rev.created_at >= cutoff and kp_tag in rev.evidence_refs:
            return True
    return False


def _find_mastered_upcoming_chunk(
    state: SeriaState, held_kp_refs: set[str]
) -> SeriaChunk | None:
    if not held_kp_refs:
        return None
    upcoming = sorted(
        (
            c
            for c in state.chunks.values()
            if not c.is_composite
            and c.status in ("queued", "ready")
            and c.horizon_tier == "near"
            and len(c.kp_refs) > 0
        ),
        key=lambda c: (c.order_key, c.id),
    )
    for chunk in upcoming:
        if all(kp in held_kp_refs for kp in chunk.kp_refs):
            return chunk
    return None


def evaluate_evidence_reaction(
    state: SeriaState,
    signal: EvidenceReactionSignal,
    *,
    recent_revisions: Sequence[RevisionRecord] = (),
    now: datetime | None = None,
    cooldown_minutes: int = DEFAULT_DETOUR_COOLDOWN_MINUTES,
    struggle_streak_threshold: int = DEFAULT_STRUGGLE_STREAK_THRESHOLD,
) -> ReactionDirective:
    """Pure deterministic decision: how (if at all) should Seria react right now?"""
    ts = now or datetime.now(UTC)
    ev_refs = list(signal.evidence_refs)
    if signal.kp_ref:
        kp_tag = f"kp:{signal.kp_ref}"
        if kp_tag not in ev_refs:
            ev_refs.append(kp_tag)

    if state.revision == 0 and not state.chunks:
        return ReactionDirective(
            kind="NO_OP",
            autonomy_level="L0",
            reason="seria_not_initialized",
            kp_ref=signal.kp_ref,
            evidence_refs=ev_refs,
        )

    if signal.finding in ("NONE", "UNSETTLED", "NO_NEXT_STEP"):
        return ReactionDirective(
            kind="NO_OP",
            autonomy_level="L0",
            reason=f"finding_not_actionable:{signal.finding}",
            kp_ref=signal.kp_ref,
            evidence_refs=ev_refs,
        )

    if signal.finding == "STRUGGLE" and signal.incorrect_streak < struggle_streak_threshold:
        return ReactionDirective(
            kind="NO_OP",
            autonomy_level="L0",
            reason=(
                f"isolated_error_no_interrupt "
                f"(streak={signal.incorrect_streak} < {struggle_streak_threshold})"
            ),
            kp_ref=signal.kp_ref,
            evidence_refs=ev_refs,
        )

    if signal.finding == "LAPSE" or (
        signal.finding == "STRUGGLE"
        and signal.incorrect_streak >= struggle_streak_threshold
    ):
        active_leaf = _find_active_leaf(state)
        if active_leaf is None:
            if signal.finding == "LAPSE":
                if _in_detour_cooldown(
                    state,
                    target_chunk_id=None,
                    kp_ref=signal.kp_ref,
                    recent_revisions=recent_revisions,
                    now=ts,
                    cooldown_minutes=cooldown_minutes,
                ):
                    return ReactionDirective(
                        kind="NO_OP",
                        autonomy_level="L0",
                        reason="detour_cooldown_active",
                        kp_ref=signal.kp_ref,
                        evidence_refs=ev_refs,
                    )
                label = signal.item_label or signal.kp_ref or "该知识点"
                return ReactionDirective(
                    kind="PROPOSE_REVIEW_INSERT",
                    autonomy_level="L2",
                    reason=f"检测到「{label}」出现遗忘回退（LAPSE），当前无进行中单元，建议新增复习补救单元",
                    kp_ref=signal.kp_ref,
                    evidence_refs=ev_refs,
                )
            return ReactionDirective(
                kind="NO_OP",
                autonomy_level="L0",
                reason="no_active_chunk_for_struggle",
                kp_ref=signal.kp_ref,
                evidence_refs=ev_refs,
            )

        if detour_depth(state.chunks, active_leaf.id) >= MAX_DETOUR_DEPTH:
            return ReactionDirective(
                kind="NO_OP",
                autonomy_level="L0",
                reason=f"detour_depth_capped (max={MAX_DETOUR_DEPTH})",
                target_chunk_id=active_leaf.id,
                kp_ref=signal.kp_ref,
                evidence_refs=ev_refs,
            )

        if _in_detour_cooldown(
            state,
            target_chunk_id=active_leaf.id,
            kp_ref=signal.kp_ref,
            recent_revisions=recent_revisions,
            now=ts,
            cooldown_minutes=cooldown_minutes,
        ):
            return ReactionDirective(
                kind="NO_OP",
                autonomy_level="L0",
                reason="detour_cooldown_active",
                target_chunk_id=active_leaf.id,
                kp_ref=signal.kp_ref,
                evidence_refs=ev_refs,
            )

        label = signal.item_label or signal.kp_ref or "当前知识点"
        trigger_desc = (
            f"「{label}」出现遗忘回退（LAPSE）"
            if signal.finding == "LAPSE"
            else f"「{label}」连续 {signal.incorrect_streak} 次作答受挫"
        )
        return ReactionDirective(
            kind="TRIGGER_DETOUR",
            autonomy_level="L3",
            reason=f"{trigger_desc}，自动压入聚焦补救单元，达标后回弹至「{active_leaf.title}」",
            target_chunk_id=active_leaf.id,
            kp_ref=signal.kp_ref,
            evidence_refs=ev_refs,
        )

    if signal.finding == "NEXT_STEP":
        held = set(signal.held_kp_refs)
        if signal.kp_ref:
            held.add(signal.kp_ref)
        mastered_chunk = _find_mastered_upcoming_chunk(state, held)
        if mastered_chunk is not None:
            pin_note = "（该单元已被你固定，仅作建议）" if mastered_chunk.pinned_by_user else ""
            return ReactionDirective(
                kind="PROPOSE_SKIP_MASTERED",
                autonomy_level="L2",
                reason=(
                    f"证据表明「{mastered_chunk.title}」覆盖的知识点已具备掌握，"
                    f"建议跳过以节省时间{pin_note}"
                ),
                target_chunk_id=mastered_chunk.id,
                kp_ref=signal.kp_ref,
                pinned_protected=mastered_chunk.pinned_by_user,
                evidence_refs=ev_refs,
            )

    return ReactionDirective(
        kind="NO_OP",
        autonomy_level="L0",
        reason="no_seria_adjustment_needed",
        kp_ref=signal.kp_ref,
        evidence_refs=ev_refs,
    )
