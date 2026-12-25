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
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ai.methods import method_names
from ai.seria.planner import (
    plan_detour_patches,
    plan_expand_patches,
    plan_initial_patches,
)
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
    PatchBatchRequest,
    ProposalDraft,
    ProposalRecord,
    SeriaPatch,
    SeriaState,
    SeriaValidationError,
    TransitionStatusPatch,
    ValidationViolation,
    apply_patches,
    commit_patches,
    create_proposal,
    evaluate_evidence_reaction,
    list_revisions,
    load_state,
)
from seria.engine import _dump_patch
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
    trigger_kind: Literal["manual", "offline_replan"] = "manual",
) -> ApplyResult:
    """Expand the next (or specified) unexpanded milestone via `seria_expand`."""
    state = await load_state(db, space_id=space_id, user_id=user_id)
    space_name, profile_summary, source_titles, _ = await _space_context_hints(
        db, space_id=space_id, user_id=user_id
    )

    learner_summary: str | None = None
    try:
        ks = await knowledge_service.derive_space_state(
            db, user_id=user_id, project_id=space_id
        )
        if ks is not None and ks.items:
            held = [it.title for it in ks.items if it.value == "held"]
            ready = [it.title for it in ks.items if it.ready]
            parts = []
            if held:
                parts.append(f"已具备：{', '.join(held[:8])}")
            if ready:
                parts.append(f"当前可学前沿：{', '.join(ready[:6])}")
            learner_summary = "；".join(parts) or None
    except Exception:
        learner_summary = None

    expand_req = await plan_expand_patches(
        state,
        space_name=space_name,
        milestone_id=milestone_id,
        learner_state_summary=learner_summary,
        user_profile_summary=profile_summary or None,
        source_titles=source_titles,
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
