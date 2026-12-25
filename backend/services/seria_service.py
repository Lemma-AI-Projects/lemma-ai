"""Seria P1 application service: 3 Space initialization paths & Rolling Horizon expand.

Sits above `backend/seria/` (pure deterministic kernel) and `backend/ai/seria/`
(LLM planners), assembling context from Space Goal, User Home, Space Sources,
and Learner State without coupling `seria/` to any AI or domain service.

Three Space initialization paths (`01-seria-design.md` §6.1):
1. `blank`        — Zero LLM. Seeds 1 primary track + 1 `meta_empty` onboarding
                    Chunk enriched with confirmed User Home interests/background.
2. `conversation` — Goal + plan notes + Space Sources -> `seria_init` LLM planner.
3. `onboarding`   — Guided onboarding goal + starting point + preferences ->
                    `seria_init` LLM planner.

Smooth upgrade: a Space that started `blank` (holding only an uncompleted
`meta_empty` Chunk) can be upgraded directly via `conversation` or `onboarding`
init — the old `meta_empty` Chunk is cleanly marked `skipped` in the same
atomic revision.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.methods import method_names
from ai.seria.planner import (
    plan_detour_patches,
    plan_expand_patches,
    plan_initial_patches,
    plan_replan_patches,
)
from models import KnowledgeEvidence
from models.doc import Page
from models.project import Project
from seria import (
    ApplyResult,
    AppendChunksPatch,
    ChunkDraft,
    CompletionSpec,
    CoordinatorFindingKind,
    CreateTrackPatch,
    EvidenceReactionSignal,
    LearnerStateSignal,
    PatchBatchRequest,
    PrecheckDecisionKind,
    ProposalDraft,
    ProposalRecord,
    SeriaPatch,
    SeriaState,
    SeriaValidationError,
    TransitionStatusPatch,
    ValidationViolation,
    apply_patches,
    clear_space_dirty_flags,
    commit_patches,
    count_offline_replans_today,
    create_proposal,
    evaluate_evidence_reaction,
    evaluate_offline_replan,
    list_revisions,
    load_state,
    rolling_horizon_status,
)
from seria.engine import _dump_patch
from seria.types import (
    DEFAULT_ACTIVE_GRACE_MINUTES,
    DEFAULT_OFFLINE_DAILY_CAP,
    ActorKind,
    Priority,
    new_track_id,
)
from services import knowledge_service, space_goal_service, user_home_service

InitMode = Literal["blank", "conversation", "onboarding"]


def _is_meta_only_state(state: SeriaState) -> str | None:
    """If `state` only contains one active/ready `meta_empty` chunk, return its id."""
    non_terminal = [
        c for c in state.chunks.values() if c.status not in ("completed", "skipped", "archived")
    ]
    if len(non_terminal) == 1 and non_terminal[0].chunk_kind == "meta_empty":
        return non_terminal[0].id
    return None


async def _space_context_hints(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
) -> tuple[str, str, list[str], str | None]:
    """Gather `(space_name, profile_summary, source_titles, active_goal_text)`."""
    space_name = (
        await db.execute(select(Project.name).where(Project.id == space_id))
    ).scalar_one_or_none() or "未命名学习空间"

    home = await user_home_service.read_user_home(db, user_id=user_id)
    profile_bits: list[str] = []
    if home.background:
        profile_bits.append(f"背景：{home.background}")
    if home.interests:
        profile_bits.append(f"兴趣：{', '.join(home.interests[:6])}")
    if home.preferences:
        profile_bits.append(f"偏好：{'; '.join(home.preferences[:5])}")
    profile_summary = " | ".join(profile_bits)

    page_titles = list(
        (
            await db.execute(
                select(Page.title)
                .where(Page.project_id == space_id, Page.kind != "folder")
                .order_by(Page.updated_at.desc())
                .limit(12)
            )
        )
        .scalars()
        .all()
    )
    source_titles = [t for t in page_titles if t and t.strip()]

    active_goal = await space_goal_service.get_active(db, project_id=space_id)
    goal_text = active_goal.target_text if active_goal is not None else None
    return space_name, profile_summary, source_titles, goal_text


async def initialize_space_seria(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    mode: InitMode,
    goal_summary: str | None = None,
    starting_point: str | None = None,
    plan_notes: str | None = None,
) -> ApplyResult:
    """Initialize a Space's Seria through one of the three official paths."""
    state = await load_state(db, space_id=space_id, user_id=user_id)
    meta_id = _is_meta_only_state(state)

    if state.revision > 0 and state.chunks:
        if mode == "blank":
            # Idempotent: blank init on an already-initialized Space returns cleanly.
            return ApplyResult(applied=False, new_state=state)
        if meta_id is None:
            raise SeriaValidationError(
                [
                    ValidationViolation(
                        rule="V01_ALREADY_INITIALIZED",
                        message=(
                            f"space already has an active Seria (rev {state.revision}); "
                            "use patches or expand instead of re-initializing"
                        ),
                    )
                ]
            )

    space_name, profile_summary, source_titles, active_goal_text = (
        await _space_context_hints(db, space_id=space_id, user_id=user_id)
    )

    if mode == "blank":
        home = await user_home_service.read_user_home(db, user_id=user_id)
        profile_hints = list(home.interests[:5])
        if home.background:
            profile_hints.insert(0, home.background)
        seed_prompts = [
            f"告诉我你在「{space_name}」最想弄明白什么？",
            "或者直接丢一份资料进来，我们从核心问题开始拆解。",
        ]
        if home.interests:
            seed_prompts.append(
                f"也可以结合你关注的「{home.interests[0]}」找一个切入点。"
            )
        req = PatchBatchRequest(
            expected_revision=state.revision,
            actor="system",
            autonomy_level="L3",
            trigger_kind="init",
            reason="空白学习空间初始化：生成 Meta Chunk 作为轻引导起点",
            evidence_refs=["init_mode:blank"],
            patches=[
                CreateTrackPatch(
                    track_id="trk_primary",
                    kind="primary_goal",
                    title=space_name,
                    priority="normal",
                ),
                AppendChunksPatch(
                    track_id="trk_primary",
                    chunks=[
                        ChunkDraft(
                            id="chk_meta_01",
                            chunk_kind="meta_empty",
                            title=f"探索「{space_name}」的起点",
                            objective="明确你想学什么或想解决的第一个问题",
                            origin="init",
                            presentation_kind="meta_onboarding",
                            horizon_tier="near",
                            payload={
                                "seed_prompts": seed_prompts,
                                "profile_hints": profile_hints,
                            },
                        )
                    ],
                ),
            ],
        )
        result, _ = await commit_patches(
            db,
            space_id=space_id,
            user_id=user_id,
            request=req,
            known_methods=method_names(),
        )
        return result

    # Path 2 (`conversation`) & Path 3 (`onboarding`): call `seria_init` planner.
    resolved_goal = (goal_summary or "").strip() or (active_goal_text or "").strip()
    if not resolved_goal:
        resolved_goal = f"系统学习并掌握「{space_name}」的核心内容"

    # If upgrading from a `meta_empty` state, dry-run against a clean copy of the
    # existing track with `meta_empty` skipped so IDs and track existence match.
    plan_req = await plan_initial_patches(
        SeriaState(space_id=space_id, user_id=user_id, revision=0),
        space_name=space_name,
        init_mode=mode,
        goal_summary=resolved_goal,
        starting_point=starting_point,
        plan_notes=plan_notes,
        user_profile_summary=profile_summary or None,
        source_titles=source_titles,
        user_id=str(user_id),
        known_methods=method_names(),
    )

    if meta_id is not None:
        # Upgrade existing `trk_primary` in place: skip old meta_empty and drop
        # the duplicate CreateTrackPatch.
        upgraded_patches = [
            TransitionStatusPatch(chunk_id=meta_id, to_status="skipped"),
            *[p for p in plan_req.patches if not isinstance(p, CreateTrackPatch)],
        ]
        plan_req = plan_req.model_copy(
            update={
                "expected_revision": state.revision,
                "patches": upgraded_patches,
            }
        )

    result, _ = await commit_patches(
        db,
        space_id=space_id,
        user_id=user_id,
        request=plan_req,
        known_methods=method_names(),
    )
    return result


async def expand_space_seria(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    milestone_id: str | None = None,
    actor: ActorKind = "global_agent",
    trigger_kind: Literal["manual", "offline_replan"] = "manual",
) -> ApplyResult:
    """Expand the next (or specified) unexpanded milestone via `seria_expand`."""
    state = await load_state(db, space_id=space_id, user_id=user_id)
    space_name, profile_summary, source_titles, _ = await _space_context_hints(
        db, space_id=space_id, user_id=user_id
    )

    learner_summary: str | None = None
    try:
        derived, _, items, _ = await knowledge_service.compute_state(
            db, project_id=space_id, user_id=user_id
        )
        if items:
            held = [
                i.label
                for i in items
                if derived.value(str(i.id)).value == "mastered"
            ]
            if held:
                learner_summary = f"已掌握：{', '.join(held[:8])}"
    except Exception:
        learner_summary = None

    expand_req = await plan_expand_patches(
        state,
        space_name=space_name,
        milestone_id=milestone_id,
        learner_state_summary=learner_summary,
        user_profile_summary=profile_summary or None,
        source_titles=source_titles,
        actor=actor,
        trigger_kind=trigger_kind,
        user_id=str(user_id),
        known_methods=method_names(),
    )
    result, _ = await commit_patches(
        db,
        space_id=space_id,
        user_id=user_id,
        request=expand_req,
        known_methods=method_names(),
    )
    return result


# ---------- P2: Real-time Detour, Learner State reactions & L2 proposals -----


@dataclass(frozen=True)
class SeriaReactionOutcome:
    """Result of reacting to Learner State evidence or an explicit Agent request."""

    reaction: Literal["no_op", "detour_pushed", "proposal_created"]
    autonomy_level: Literal["L0", "L2", "L3"]
    reason: str
    revision: int | None = None
    detour_chunk_ids: list[str] = field(default_factory=list)
    target_chunk_id: str | None = None
    proposal_id: str | None = None
    evidence_refs: list[str] = field(default_factory=list)
    created: bool = True

    def to_digest_event(self) -> dict[str, Any]:
        return {
            "kind": self.reaction,
            "autonomyLevel": self.autonomy_level,
            "reason": self.reason,
            "revision": self.revision,
            "targetChunkId": self.target_chunk_id,
            "detourChunkIds": list(self.detour_chunk_ids),
            "proposalId": self.proposal_id,
            "evidenceRefs": list(self.evidence_refs),
        }


def _active_leaf_id(state: SeriaState) -> str | None:
    actives = [
        c
        for c in state.chunks.values()
        if not c.is_composite and c.status == "active"
    ]
    if not actives:
        return None
    actives.sort(key=lambda c: (c.order_key, c.id))
    return actives[0].id


async def trigger_detour(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    confusion_summary: str,
    target_chunk_id: str | None = None,
    kp_ref: str | None = None,
    evidence_refs: list[str] | None = None,
    thread_id: str | None = None,
) -> tuple[ApplyResult, ProposalRecord | None]:
    """Plan and push 1-2 remedial Detour Chunks onto the active Leaf Chunk."""
    state = await load_state(db, space_id=space_id, user_id=user_id)
    resolved_target = target_chunk_id or _active_leaf_id(state)
    if resolved_target is None:
        raise SeriaValidationError(
            [
                ValidationViolation(
                    rule="V06_ACTIVE_AND_DETOUR_LIMITS",
                    message="no active leaf chunk available to push a detour onto",
                )
            ]
        )

    space_name, _, _, _ = await _space_context_hints(
        db, space_id=space_id, user_id=user_id
    )
    detour_req = await plan_detour_patches(
        state,
        space_name=space_name,
        target_chunk_id=resolved_target,
        confusion_summary=confusion_summary,
        kp_ref=kp_ref,
        evidence_refs=evidence_refs,
        thread_id=thread_id,
        user_id=str(user_id),
        known_methods=method_names(),
    )
    return await commit_patches(
        db,
        space_id=space_id,
        user_id=user_id,
        request=detour_req,
        known_methods=method_names(),
    )


async def create_adjustment_proposal(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    summary: str,
    reason: str,
    patches: list[SeriaPatch],
    evidence_refs: list[str] | None = None,
    actor: Literal["global_agent", "offline_replan", "system"] = "global_agent",
) -> tuple[ProposalRecord, bool]:
    """Validate hard invariants and queue an L2 proposal (never mutates directly)."""
    state = await load_state(db, space_id=space_id, user_id=user_id)
    dry_req = PatchBatchRequest(
        expected_revision=state.revision,
        actor=actor,
        autonomy_level="L2",
        trigger_kind="proposal_accept",
        reason=reason,
        evidence_refs=list(evidence_refs or []),
        patches=patches,
        approved_proposal=True,
        allow_l2_escalation=False,
    )
    # Zero-Trust dry-run: refuse structurally broken proposals (cycles, bad IDs,
    # mutating completed history) before they ever reach the user's inbox.
    apply_patches(state, dry_req, known_methods=method_names())

    draft = ProposalDraft(
        base_revision=state.revision,
        actor=actor,
        summary=summary.strip() or reason.strip()[:200],
        reason=reason.strip(),
        patches=[_dump_patch(p) for p in patches],
        evidence_refs=list(evidence_refs or []),
    )
    return await create_proposal(
        db, space_id=space_id, user_id=user_id, draft=draft
    )


async def react_to_learner_evidence(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    finding: CoordinatorFindingKind,
    item_label: str,
    kp_ref: str | None = None,
    incorrect_streak: int = 0,
    held_kp_refs: list[str] | None = None,
    evidence_refs: list[str] | None = None,
    conversation_id: uuid.UUID | None = None,
) -> SeriaReactionOutcome:
    """Evaluate a newly written Learner State signal and act within L0/L2/L3 bounds."""
    state = await load_state(db, space_id=space_id, user_id=user_id)
    recent_revs = await list_revisions(db, space_id=space_id, limit=20)
    directive = evaluate_evidence_reaction(
        state,
        EvidenceReactionSignal(
            finding=finding,
            kp_ref=kp_ref,
            item_label=item_label,
            incorrect_streak=incorrect_streak,
            held_kp_refs=list(held_kp_refs or []),
            evidence_refs=list(evidence_refs or []),
        ),
        recent_revisions=recent_revs,
    )

    if directive.kind == "NO_OP":
        return SeriaReactionOutcome(
            reaction="no_op",
            autonomy_level="L0",
            reason=directive.reason,
            target_chunk_id=directive.target_chunk_id,
            evidence_refs=directive.evidence_refs,
            created=False,
        )

    if directive.kind == "TRIGGER_DETOUR" and directive.target_chunk_id is not None:
        result, prop = await trigger_detour(
            db,
            space_id=space_id,
            user_id=user_id,
            target_chunk_id=directive.target_chunk_id,
            confusion_summary=directive.reason,
            kp_ref=directive.kp_ref,
            evidence_refs=directive.evidence_refs,
            thread_id=str(conversation_id) if conversation_id else None,
        )
        if result.applied:
            detour_ids = [
                c.id
                for c in result.new_state.chunks.values()
                if c.detour_of == directive.target_chunk_id
                and c.created_revision == result.new_state.revision
            ]
            return SeriaReactionOutcome(
                reaction="detour_pushed",
                autonomy_level="L3",
                reason=directive.reason,
                revision=result.new_state.revision,
                target_chunk_id=directive.target_chunk_id,
                detour_chunk_ids=detour_ids,
                evidence_refs=directive.evidence_refs,
            )
        if prop is not None:
            return SeriaReactionOutcome(
                reaction="proposal_created",
                autonomy_level="L2",
                reason=directive.reason,
                target_chunk_id=directive.target_chunk_id,
                proposal_id=str(prop.id),
                evidence_refs=directive.evidence_refs,
            )

    if (
        directive.kind == "PROPOSE_SKIP_MASTERED"
        and directive.target_chunk_id is not None
    ):
        target_chunk = state.chunks.get(directive.target_chunk_id)
        title = target_chunk.title if target_chunk else directive.target_chunk_id
        prop, created = await create_adjustment_proposal(
            db,
            space_id=space_id,
            user_id=user_id,
            summary=f"建议跳过已掌握单元「{title}」",
            reason=directive.reason,
            patches=[
                TransitionStatusPatch(
                    chunk_id=directive.target_chunk_id, to_status="skipped"
                )
            ],
            evidence_refs=directive.evidence_refs,
            actor="global_agent",
        )
        return SeriaReactionOutcome(
            reaction="proposal_created",
            autonomy_level="L2",
            reason=directive.reason,
            target_chunk_id=directive.target_chunk_id,
            proposal_id=str(prop.id),
            evidence_refs=directive.evidence_refs,
            created=created,
        )

    if directive.kind == "PROPOSE_REVIEW_INSERT":
        primary_tracks = [
            t for t in state.tracks.values() if t.status == "active"
        ]
        if not primary_tracks:
            return SeriaReactionOutcome(
                reaction="no_op",
                autonomy_level="L0",
                reason="no_active_track_for_review_proposal",
                evidence_refs=directive.evidence_refs,
                created=False,
            )
        primary_tracks.sort(
            key=lambda t: (0 if t.kind == "primary_goal" else 1, t.id)
        )
        track = primary_tracks[0]
        label = item_label or kp_ref or "易混知识点"
        review_chunk = ChunkDraft(
            chunk_kind="contrastive_drill",
            title=f"巩固复习：{label}",
            objective=f"针对近期遗忘回退，重新稳固「{label}」的核心辨析与应用",
            origin="remedial_detour",
            priority="high",
            method_hint="socratic",
            presentation_kind="terrafly_board",
            horizon_tier="near",
            kp_refs=[kp_ref] if kp_ref else [],
            completion_spec=CompletionSpec(
                rule="evidence_threshold",
                evidence_target=f"独立正确完成 2 道「{label}」巩固题",
                min_correct_streak=2,
            ),
        )
        prop, created = await create_adjustment_proposal(
            db,
            space_id=space_id,
            user_id=user_id,
            summary=f"建议新增复习单元「巩固复习：{label}」",
            reason=directive.reason,
            patches=[
                AppendChunksPatch(track_id=track.id, chunks=[review_chunk])
            ],
            evidence_refs=directive.evidence_refs,
            actor="global_agent",
        )
        return SeriaReactionOutcome(
            reaction="proposal_created",
            autonomy_level="L2",
            reason=directive.reason,
            proposal_id=str(prop.id),
            evidence_refs=directive.evidence_refs,
            created=created,
        )

    return SeriaReactionOutcome(
        reaction="no_op",
        autonomy_level="L0",
        reason="unhandled_directive",
        evidence_refs=directive.evidence_refs,
        created=False,
    )


# ---------- P3: Multi-track creation & Offline Replan orchestration ----------


@dataclass(frozen=True)
class OfflineReplanOutcome:
    """Structured result of evaluating / running offline replan for one Space."""

    space_id: uuid.UUID
    decision: PrecheckDecisionKind
    reason: str
    llm_called: bool = False
    applied: bool = False
    escalated_to_proposal: bool = False
    dirty_flags_cleared: bool = False
    revision: int = 0
    proposal: ProposalRecord | None = None
    target_track_ids: list[str] = field(default_factory=list)


async def create_space_track(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    kind: Literal["exploration", "review"],
    title: str,
    priority: Priority = "normal",
    initial_chunks: list[ChunkDraft] | None = None,
    actor: ActorKind = "user",
    reason: str | None = None,
    evidence_refs: list[str] | None = None,
) -> tuple[ApplyResult, ProposalRecord | None]:
    """Create a secondary `exploration` or `review` track (bounded by V11 <= 3)."""
    state = await load_state(db, space_id=space_id, user_id=user_id)
    track_id = new_track_id()
    patches: list[SeriaPatch] = [
        CreateTrackPatch(
            track_id=track_id,
            kind=kind,
            title=title.strip(),
            priority=priority,
        )
    ]
    if initial_chunks:
        patches.append(
            AppendChunksPatch(
                track_id=track_id,
                chunks=list(initial_chunks),
            )
        )
    is_user = actor == "user"
    req = PatchBatchRequest(
        expected_revision=state.revision,
        actor=actor,
        autonomy_level="user" if is_user else "L2",
        trigger_kind="manual" if is_user else "offline_replan",
        reason=(reason or f"新建{('探索' if kind == 'exploration' else '复习')}轨道：{title.strip()}"),
        evidence_refs=list(evidence_refs or []),
        patches=patches,
        allow_l2_escalation=not is_user,
        proposal_summary=f"建议新建{('探索' if kind == 'exploration' else '复习')}轨道「{title.strip()}」",
    )
    return await commit_patches(
        db,
        space_id=space_id,
        user_id=user_id,
        request=req,
        known_methods=method_names(),
    )


async def collect_learner_signals_for_space(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    last_planned_at: datetime | None = None,
) -> tuple[LearnerStateSignal, list[str], list[str]]:
    """Read-only projection from Learner State + Space Goal into `LearnerStateSignal`."""
    derived, _, items, _ = await knowledge_service.compute_state(
        db, project_id=space_id, user_id=user_id
    )
    evidences = await knowledge_service.list_evidence(
        db, project_id=space_id, user_id=user_id
    )

    lapsed_refs: list[str] = []
    weak_refs: list[str] = []
    mastered_refs: list[str] = []
    evidence_refs: list[str] = []
    recent_lines: list[str] = []

    if items:
        ev_by_item: dict[uuid.UUID, list[KnowledgeEvidence]] = {}
        for ev in evidences:
            ev_by_item.setdefault(ev.item_id, []).append(ev)

        label_by_id = {i.id: i.label for i in items}
        for ev in evidences[-5:]:
            lbl = label_by_id.get(ev.item_id, str(ev.item_id))
            recent_lines.append(
                f"- [{ev.verdict}/{ev.tier}] {lbl} ({ev.created_at.strftime('%Y-%m-%d %H:%M')})"
            )
            evidence_refs.append(f"knowledge_evidence:{ev.id}")

        for item in items:
            iid_str = str(item.id)
            item_evs = ev_by_item.get(item.id, [])
            if not item_evs:
                continue
            val = derived.value(iid_str).value
            had_correct = any(e.verdict == "correct" for e in item_evs[:-1])
            latest = item_evs[-1]
            # Count trailing incorrect streak
            streak = 0
            for e in reversed(item_evs):
                if e.verdict == "incorrect":
                    streak += 1
                else:
                    break

            if had_correct and latest.verdict == "incorrect":
                if iid_str not in lapsed_refs:
                    lapsed_refs.append(iid_str)
                if item.label and item.label not in lapsed_refs:
                    lapsed_refs.append(item.label)
            elif val == "not_mastered" and streak >= 2:
                if iid_str not in weak_refs:
                    weak_refs.append(iid_str)
                if item.label and item.label not in weak_refs:
                    weak_refs.append(item.label)
            elif val == "mastered":
                is_new = last_planned_at is None or latest.created_at > last_planned_at
                if is_new:
                    if iid_str not in mastered_refs:
                        mastered_refs.append(iid_str)
                    if item.label and item.label not in mastered_refs:
                        mastered_refs.append(item.label)

    deadline_shifted = False
    active_goal = await space_goal_service.get_active(db, project_id=space_id)
    if (
        active_goal is not None
        and last_planned_at is not None
        and active_goal.updated_at > last_planned_at
    ):
        deadline_shifted = True

    return (
        LearnerStateSignal(
            lapsed_kp_refs=lapsed_refs,
            weak_blocker_kp_refs=weak_refs,
            newly_mastered_kp_refs=mastered_refs,
            deadline_shifted=deadline_shifted,
        ),
        recent_lines,
        evidence_refs,
    )


async def run_offline_replan_for_space(
    db: AsyncSession,
    *,
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    now: datetime | None = None,
    force_ignore_grace: bool = False,
    dry_run: bool = False,
    active_grace_minutes: int = DEFAULT_ACTIVE_GRACE_MINUTES,
    daily_cap: int = DEFAULT_OFFLINE_DAILY_CAP,
) -> OfflineReplanOutcome:
    """Run the zero-LLM precheck gate and (only if needed) EXPAND or REPLAN."""
    ts = now or datetime.now(UTC)
    state = await load_state(db, space_id=space_id, user_id=user_id)
    signals, recent_lines, evidence_refs = await collect_learner_signals_for_space(
        db, space_id=space_id, user_id=user_id, last_planned_at=state.last_planned_at
    )
    replan_count_today = await count_offline_replans_today(
        db, space_id=space_id, now=ts
    )

    precheck = evaluate_offline_replan(
        state,
        signals=signals,
        replan_count_today=replan_count_today,
        now=ts,
        active_grace_minutes=0 if force_ignore_grace else active_grace_minutes,
        daily_cap=daily_cap,
    )

    if dry_run:
        return OfflineReplanOutcome(
            space_id=space_id,
            decision=precheck.decision,
            reason=precheck.reason,
            llm_called=False,
            applied=False,
            revision=state.revision,
            target_track_ids=list(precheck.target_track_ids),
        )

    if precheck.decision == "NO_OP":
        cleared = False
        if precheck.clear_dirty_flags and state.dirty_flags:
            cleared = await clear_space_dirty_flags(
                db,
                space_id=space_id,
                user_id=user_id,
                expected_revision=state.revision,
                planned_at=ts,
            )
        return OfflineReplanOutcome(
            space_id=space_id,
            decision="NO_OP",
            reason=precheck.reason,
            llm_called=False,
            applied=False,
            dirty_flags_cleared=cleared,
            revision=state.revision,
            target_track_ids=[],
        )

    if precheck.decision == "EXPAND":
        target_mid: str | None = None
        for hs in rolling_horizon_status(state):
            if hs.track_id in precheck.target_track_ids and hs.unexpanded_milestone_ids:
                target_mid = hs.unexpanded_milestone_ids[0]
                break
        result = await expand_space_seria(
            db,
            space_id=space_id,
            user_id=user_id,
            milestone_id=target_mid,
            actor="offline_replan",
            trigger_kind="offline_replan",
        )
        return OfflineReplanOutcome(
            space_id=space_id,
            decision="EXPAND",
            reason=precheck.reason,
            llm_called=True,
            applied=result.applied,
            revision=result.new_state.revision,
            target_track_ids=list(precheck.target_track_ids),
        )

    # precheck.decision == "REPLAN"
    space_name, _, _, _ = await _space_context_hints(
        db, space_id=space_id, user_id=user_id
    )
    req, force_l2 = await plan_replan_patches(
        state,
        space_name=space_name,
        signals=signals,
        recent_evidence_lines=recent_lines,
        evidence_refs=evidence_refs,
        user_id=str(user_id),
        known_methods=method_names(),
    )
    if req is None:
        cleared = await clear_space_dirty_flags(
            db,
            space_id=space_id,
            user_id=user_id,
            expected_revision=state.revision,
            planned_at=ts,
        )
        return OfflineReplanOutcome(
            space_id=space_id,
            decision="REPLAN",
            reason=f"{precheck.reason}:planner_no_change",
            llm_called=True,
            applied=False,
            dirty_flags_cleared=cleared,
            revision=state.revision,
            target_track_ids=list(precheck.target_track_ids),
        )

    if force_l2:
        prop, _ = await create_adjustment_proposal(
            db,
            space_id=space_id,
            user_id=user_id,
            summary=req.proposal_summary or req.reason[:200],
            reason=req.reason,
            patches=req.patches,
            evidence_refs=req.evidence_refs,
            actor="offline_replan",
        )
        await clear_space_dirty_flags(
            db,
            space_id=space_id,
            user_id=user_id,
            expected_revision=state.revision,
            planned_at=ts,
        )
        return OfflineReplanOutcome(
            space_id=space_id,
            decision="REPLAN",
            reason=precheck.reason,
            llm_called=True,
            applied=False,
            escalated_to_proposal=True,
            dirty_flags_cleared=True,
            revision=state.revision,
            proposal=prop,
            target_track_ids=list(precheck.target_track_ids),
        )

    result, prop = await commit_patches(
        db,
        space_id=space_id,
        user_id=user_id,
        request=req,
        known_methods=method_names(),
    )
    if result.escalated_to_proposal:
        await clear_space_dirty_flags(
            db,
            space_id=space_id,
            user_id=user_id,
            expected_revision=state.revision,
            planned_at=ts,
        )
    return OfflineReplanOutcome(
        space_id=space_id,
        decision="REPLAN",
        reason=precheck.reason,
        llm_called=True,
        applied=result.applied,
        escalated_to_proposal=result.escalated_to_proposal,
        dirty_flags_cleared=True,
        revision=result.new_state.revision,
        proposal=prop,
        target_track_ids=list(precheck.target_track_ids),
    )
