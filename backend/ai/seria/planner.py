"""LLM Planner adapter for Seria P1 (`seria_init` & `seria_expand`).

Follows the Zero-Trust discipline from `ai/free_course/teaching/planner.py`:
- Prompts cannot guarantee DAG acyclicity, valid Method names, payload shapes,
  or depth bounds. Every LLM output is translated into a `PatchBatchRequest`
  and dry-run validated against the pure `seria.apply_patches` kernel.
- On validation failure, feeds the exact structured `ValidationViolation`
  reasons back to the model for at most **1 retry**; if still invalid, raises
  `SeriaValidationError` cleanly without mutating the database.
"""

from __future__ import annotations

from collections.abc import Collection
from typing import Any

from ai.client import ai_client
from ai.methods import method_names
from ai.seria.types import (
    PlannedEdge,
    PlannedNearChunk,
    SeriaDetourPlan,
    SeriaExpandPlan,
    SeriaInitPlan,
    SeriaReplanPlan,
)
from ai.types import AIUseCase
from seria import (
    AppendChunksPatch,
    Checkpoint,
    ChunkDraft,
    CreateTrackPatch,
    LearnerStateSignal,
    PatchBatchRequest,
    PushDetourPatch,
    ReorderChunksPatch,
    SeriaEdge,
    SeriaState,
    SeriaValidationError,
    TransitionStatusPatch,
    apply_patches,
    rolling_horizon_status,
)
from seria.errors import ValidationViolation
from seria.types import PAYLOAD_SCHEMA_BY_KIND, ActorKind

_MAX_PLANNER_ATTEMPTS = 2


def _sanitize_payload(chunk: PlannedNearChunk) -> dict[str, Any]:
    """Preserve valid typed keys and move unknown top-level keys into `extra`.

    Prevents benign extra annotations from triggering V09 while still letting
    real type mismatches fail loudly inside `seria.validator`.
    """
    schema = PAYLOAD_SCHEMA_BY_KIND[chunk.chunk_kind]
    allowed_fields = set(schema.model_fields.keys())
    clean: dict[str, Any] = {}
    extra: dict[str, Any] = dict(chunk.payload.get("extra", {})) if isinstance(
        chunk.payload.get("extra"), dict
    ) else {}
    for k, v in chunk.payload.items():
        if k == "extra":
            continue
        if k in allowed_fields:
            clean[k] = v
        else:
            extra[k] = v
    if extra:
        clean["extra"] = extra
    return clean


def _to_leaf_draft(
    item: PlannedNearChunk, *, origin: str
) -> ChunkDraft:
    return ChunkDraft(
        id=item.id.strip(),
        chunk_kind=item.chunk_kind,
        is_composite=False,
        title=item.title.strip(),
        objective=item.objective.strip(),
        origin=origin,  # type: ignore[arg-type]
        priority=item.priority,
        method_hint=item.method_hint,
        presentation_kind=item.presentation_kind,
        horizon_tier="near",
        kp_refs=list(item.kp_refs),
        source_refs=list(item.source_refs),
        completion_spec=item.completion_spec,
        payload=_sanitize_payload(item),
    )


def _format_violations(exc: SeriaValidationError) -> str:
    lines = [f"- [{v.rule}] {v.message}" for v in exc.violations]
    return "\n".join(lines) if lines else str(exc)


def build_init_patch_request(
    plan: SeriaInitPlan,
    *,
    expected_revision: int,
    track_id: str = "trk_primary",
    evidence_refs: list[str] | None = None,
) -> PatchBatchRequest:
    """Translate a structured `SeriaInitPlan` into an atomic `PatchBatchRequest`."""
    patches: list[Any] = [
        CreateTrackPatch(
            track_id=track_id,
            kind="primary_goal",
            title=plan.track_title.strip(),
            priority=plan.track_priority,
        )
    ]

    expanded_milestone_ids = {
        c.parent_milestone_id
        for c in plan.near_chunks
        if c.parent_milestone_id is not None
    }
    milestone_ids: set[str] = set()
    if plan.milestones:
        milestone_drafts: list[ChunkDraft] = []
        for m in plan.milestones:
            mid = m.id.strip()
            milestone_ids.add(mid)
            is_expanded = mid in expanded_milestone_ids
            milestone_drafts.append(
                ChunkDraft(
                    id=mid,
                    chunk_kind="milestone_group",
                    is_composite=True,
                    title=m.title.strip(),
                    objective=m.objective.strip(),
                    status="queued" if is_expanded else "draft",
                    origin="milestone",
                    horizon_tier="near" if is_expanded else "far",
                    presentation_kind="terrafly_board",
                    payload={
                        "target_outcomes": list(m.target_outcomes),
                        **(
                            {"estimated_chunks": m.estimated_chunks}
                            if m.estimated_chunks is not None
                            else {}
                        ),
                    },
                )
            )
        patches.append(AppendChunksPatch(track_id=track_id, chunks=milestone_drafts))

    # Group near chunks by parent_milestone_id (preserving order)
    grouped: dict[str | None, list[ChunkDraft]] = {}
    leaf_ids: set[str] = set()
    for nc in plan.near_chunks:
        pid = nc.parent_milestone_id.strip() if nc.parent_milestone_id else None
        if pid is not None and pid not in milestone_ids:
            pid = None
        draft = _to_leaf_draft(nc, origin="init")
        leaf_ids.add(draft.id or "")
        grouped.setdefault(pid, []).append(draft)

    all_edges = [
        SeriaEdge(
            before_id=e.before_id.strip(),
            after_id=e.after_id.strip(),
            edge_kind=e.edge_kind,
        )
        for e in plan.edges
        if e.before_id.strip() in leaf_ids and e.after_id.strip() in leaf_ids
    ]

    # Attach edges on the final AppendChunksPatch so all endpoints exist first.
    group_items = list(grouped.items())
    for idx, (pid, drafts) in enumerate(group_items):
        is_last = idx == len(group_items) - 1
        patches.append(
            AppendChunksPatch(
                track_id=track_id,
                parent_id=pid,
                chunks=drafts,
                edges=all_edges if is_last else [],
            )
        )

    return PatchBatchRequest(
        expected_revision=expected_revision,
        actor="global_agent",
        autonomy_level="L3",
        trigger_kind="init",
        reason=plan.reason.strip(),
        evidence_refs=list(evidence_refs or []),
        patches=patches,
    )


def build_expand_patch_request(
    state: SeriaState,
    plan: SeriaExpandPlan,
    *,
    milestone_id: str,
    actor: ActorKind = "global_agent",
    trigger_kind: str = "manual",
    evidence_refs: list[str] | None = None,
) -> PatchBatchRequest:
    """Translate a `SeriaExpandPlan` into an atomic Rolling Horizon expansion batch."""
    milestone = state.chunks.get(milestone_id)
    if milestone is None or not milestone.is_composite:
        raise SeriaValidationError(
            [
                ValidationViolation(
                    rule="V05_TREE_DEPTH_EXCEEDED",
                    chunk_id=milestone_id,
                    message=f"milestone {milestone_id!r} not found or not composite",
                )
            ]
        )

    patches: list[Any] = []
    if milestone.status == "draft":
        patches.append(
            TransitionStatusPatch(chunk_id=milestone.id, to_status="queued")
        )

    leaf_drafts: list[ChunkDraft] = []
    leaf_ids: set[str] = set()
    for nc in plan.near_chunks:
        draft = _to_leaf_draft(nc, origin="offline_replan")
        leaf_drafts.append(draft)
        if draft.id:
            leaf_ids.add(draft.id)

    # Allow edges among new leaves AND from existing chunks into new leaves.
    valid_ids = set(state.chunks.keys()) | leaf_ids
    edges = [
        SeriaEdge(
            before_id=e.before_id.strip(),
            after_id=e.after_id.strip(),
            edge_kind=e.edge_kind,
        )
        for e in plan.edges
        if e.before_id.strip() in valid_ids and e.after_id.strip() in valid_ids
    ]

    patches.append(
        AppendChunksPatch(
            track_id=milestone.track_id,
            parent_id=milestone.id,
            chunks=leaf_drafts,
            edges=edges,
        )
    )

    return PatchBatchRequest(
        expected_revision=state.revision,
        actor=actor,
        autonomy_level="L3",
        trigger_kind=trigger_kind,  # type: ignore[arg-type]
        reason=plan.reason.strip(),
        evidence_refs=list(evidence_refs or []),
        patches=patches,
        allow_l2_escalation=actor == "offline_replan",
    )


async def plan_initial_patches(
    state: SeriaState,
    *,
    space_name: str,
    init_mode: str,
    goal_summary: str,
    starting_point: str | None = None,
    plan_notes: str | None = None,
    user_profile_summary: str | None = None,
    source_titles: list[str] | None = None,
    user_id: str | None = None,
    known_methods: Collection[str] | None = None,
) -> PatchBatchRequest:
    """Call `AIUseCase.SERIA_INIT` and Zero-Trust validate (max 1 retry)."""
    methods = list(known_methods) if known_methods is not None else method_names()
    prompt_parts = [
        f"学习空间：{space_name}",
        f"初始化模式：{init_mode}",
        f"学习目标：{goal_summary}",
        f"可用教学方法（method_hint 只能从这里选）：{', '.join(methods)}",
    ]
    if starting_point:
        prompt_parts.append(f"用户起点 / 已有基础：{starting_point}")
    if plan_notes:
        prompt_parts.append(f"对话中已形成的计划/要求：{plan_notes}")
    if user_profile_summary:
        prompt_parts.append(f"用户画像摘要：{user_profile_summary}")
    if source_titles:
        prompt_parts.append(f"空间已有资料：{', '.join(source_titles[:10])}")

    base_prompt = "\n".join(prompt_parts)
    complaint = ""
    last_exc: SeriaValidationError | None = None

    for _ in range(_MAX_PLANNER_ATTEMPTS):
        plan = await ai_client.generate(
            AIUseCase.SERIA_INIT,
            base_prompt + complaint,
            SeriaInitPlan,
            user_id=user_id,
            prompt_vars={"known_methods": ", ".join(methods)},
        )
        req = build_init_patch_request(
            plan,
            expected_revision=state.revision,
            evidence_refs=[f"init_mode:{init_mode}"],
        )
        try:
            # Zero-Trust dry-run against pure deterministic kernel before returning.
            apply_patches(state, req, known_methods=methods)
            return req
        except SeriaValidationError as exc:
            last_exc = exc
            complaint = (
                "\n\n上一次输出的序列未通过确定性校验，请修正以下问题后重新输出：\n"
                + _format_violations(exc)
            )

    assert last_exc is not None
    raise last_exc


async def plan_expand_patches(
    state: SeriaState,
    *,
    space_name: str,
    milestone_id: str | None = None,
    learner_state_summary: str | None = None,
    user_profile_summary: str | None = None,
    source_titles: list[str] | None = None,
    actor: ActorKind = "global_agent",
    trigger_kind: str = "manual",
    user_id: str | None = None,
    known_methods: Collection[str] | None = None,
) -> PatchBatchRequest:
    """Call `AIUseCase.SERIA_EXPAND` for an unexpanded milestone (max 1 retry)."""
    methods = list(known_methods) if known_methods is not None else method_names()

    target_mid = milestone_id
    if target_mid is None:
        statuses = rolling_horizon_status(state)
        for st in statuses:
            if st.unexpanded_milestone_ids:
                target_mid = st.unexpanded_milestone_ids[0]
                break
    if target_mid is None or target_mid not in state.chunks:
        raise SeriaValidationError(
            [
                ValidationViolation(
                    rule="V05_TREE_DEPTH_EXCEEDED",
                    chunk_id=target_mid,
                    message="no unexpanded milestone available to expand",
                )
            ]
        )

    milestone = state.chunks[target_mid]
    existing_ids = sorted(state.chunks.keys())
    completed_titles = [
        c.title for c in state.chunks.values() if c.status == "completed"
    ]

    prompt_parts = [
        f"学习空间：{space_name}",
        f"待展开的里程碑：id={milestone.id}, 标题={milestone.title}",
        f"里程碑目标：{milestone.objective or '（由标题与上下文推断）'}",
        f"里程碑载荷：{milestone.payload}",
        f"已存在的 chunk id（新 chunk id 严禁冲突）：{', '.join(existing_ids[:30])}",
        f"可用教学方法（method_hint 只能从这里选）：{', '.join(methods)}",
    ]
    if completed_titles:
        prompt_parts.append(f"已完成单元：{', '.join(completed_titles[-6:])}")
    if learner_state_summary:
        prompt_parts.append(f"当前 Learner State：{learner_state_summary}")
    if user_profile_summary:
        prompt_parts.append(f"用户画像摘要：{user_profile_summary}")
    if source_titles:
        prompt_parts.append(f"空间已有资料：{', '.join(source_titles[:10])}")

    base_prompt = "\n".join(prompt_parts)
    complaint = ""
    last_exc: SeriaValidationError | None = None

    for _ in range(_MAX_PLANNER_ATTEMPTS):
        plan = await ai_client.generate(
            AIUseCase.SERIA_EXPAND,
            base_prompt + complaint,
            SeriaExpandPlan,
            user_id=user_id,
            prompt_vars={"known_methods": ", ".join(methods)},
        )
        req = build_expand_patch_request(
            state,
            plan,
            milestone_id=milestone.id,
            actor=actor,
            trigger_kind=trigger_kind,
            evidence_refs=[f"expand_milestone:{milestone.id}"],
        )
        try:
            apply_patches(state, req, known_methods=methods)
            return req
        except SeriaValidationError as exc:
            last_exc = exc
            complaint = (
                "\n\n上一次展开未通过确定性校验，请修正以下问题后重新输出：\n"
                + _format_violations(exc)
            )

    assert last_exc is not None
    raise last_exc


def build_detour_patch_request(
    state: SeriaState,
    plan: SeriaDetourPlan,
    *,
    target_chunk_id: str,
    kp_ref: str | None = None,
    evidence_refs: list[str] | None = None,
    thread_id: str | None = None,
) -> PatchBatchRequest:
    """Translate a `SeriaDetourPlan` into an L3 `PushDetourPatch` batch."""
    target = state.chunks.get(target_chunk_id)
    if target is None:
        raise SeriaValidationError(
            [
                ValidationViolation(
                    rule="V06_ACTIVE_AND_DETOUR_LIMITS",
                    chunk_id=target_chunk_id,
                    message=f"detour target chunk {target_chunk_id!r} not found",
                )
            ]
        )

    drafts: list[ChunkDraft] = []
    for nc in plan.detour_chunks:
        draft = _to_leaf_draft(nc, origin="remedial_detour")
        if kp_ref and kp_ref not in draft.kp_refs:
            draft.kp_refs.append(kp_ref)
        drafts.append(draft)

    checkpoint: Checkpoint | None = None
    if plan.checkpoint_summary.strip() or target.checkpoint is not None:
        if target.checkpoint is not None:
            checkpoint = target.checkpoint.model_copy(
                update={
                    "summary": plan.checkpoint_summary.strip() or target.checkpoint.summary,
                    **(
                        {"thread_id": thread_id}
                        if thread_id is not None
                        else {}
                    ),
                }
            )
        else:
            checkpoint = Checkpoint(
                thread_id=thread_id or state.active_thread_id,
                step_index=0,
                summary=plan.checkpoint_summary.strip(),
            )

    ev_refs = list(evidence_refs or [])
    if kp_ref:
        kp_tag = f"kp:{kp_ref}"
        if kp_tag not in ev_refs:
            ev_refs.append(kp_tag)

    return PatchBatchRequest(
        expected_revision=state.revision,
        actor="global_agent",
        autonomy_level="L3",
        trigger_kind="detour",
        reason=plan.reason.strip(),
        evidence_refs=ev_refs,
        patches=[
            PushDetourPatch(
                target_chunk_id=target_chunk_id,
                detour_chunks=drafts,
                reason=plan.reason.strip(),
                checkpoint=checkpoint,
            )
        ],
        allow_l2_escalation=True,
    )


async def plan_detour_patches(
    state: SeriaState,
    *,
    space_name: str,
    target_chunk_id: str,
    confusion_summary: str,
    kp_ref: str | None = None,
    evidence_refs: list[str] | None = None,
    thread_id: str | None = None,
    user_id: str | None = None,
    known_methods: Collection[str] | None = None,
) -> PatchBatchRequest:
    """Call `AIUseCase.SERIA_DETOUR` and Zero-Trust validate (max 1 retry)."""
    methods = list(known_methods) if known_methods is not None else method_names()
    target = state.chunks.get(target_chunk_id)
    if target is None:
        raise SeriaValidationError(
            [
                ValidationViolation(
                    rule="V06_ACTIVE_AND_DETOUR_LIMITS",
                    chunk_id=target_chunk_id,
                    message=f"detour target chunk {target_chunk_id!r} not found",
                )
            ]
        )

    existing_ids = sorted(state.chunks.keys())
    prompt_parts = [
        f"学习空间：{space_name}",
        f"当前被中断的主线单元：id={target.id}, 标题={target.title}, 目标={target.objective}",
        f"触发补救的具体问题/混淆：{confusion_summary}",
        f"已存在的 chunk id（新 ID 严禁冲突）：{', '.join(existing_ids[:30])}",
        f"可用教学方法（method_hint 只能从这里选）：{', '.join(methods)}",
    ]
    if kp_ref:
        prompt_parts.append(f"关联知识点标识：{kp_ref}")

    base_prompt = "\n".join(prompt_parts)
    complaint = ""
    last_exc: SeriaValidationError | None = None

    for _ in range(_MAX_PLANNER_ATTEMPTS):
        plan = await ai_client.generate(
            AIUseCase.SERIA_DETOUR,
            base_prompt + complaint,
            SeriaDetourPlan,
            user_id=user_id,
            prompt_vars={"known_methods": ", ".join(methods)},
        )
        req = build_detour_patch_request(
            state,
            plan,
            target_chunk_id=target_chunk_id,
            kp_ref=kp_ref,
            evidence_refs=evidence_refs,
            thread_id=thread_id,
        )
        try:
            apply_patches(state, req, known_methods=methods)
            return req
        except SeriaValidationError as exc:
            last_exc = exc
            complaint = (
                "\n\n上一次补救规划未通过确定性校验，请修正以下问题后重新输出：\n"
                + _format_violations(exc)
            )

    assert last_exc is not None
    raise last_exc


def build_replan_patch_request(
    state: SeriaState,
    plan: SeriaReplanPlan,
    *,
    evidence_refs: list[str] | None = None,
) -> tuple[PatchBatchRequest | None, bool]:
    """Translate a `SeriaReplanPlan` into an incremental `PatchBatchRequest`.

    Returns `(request_or_none, force_l2)`. `request` is `None` when the planner
    concluded no changes are needed. `force_l2` is True whenever the batch skips
    unstarted chunks or creates a new non-user track so the learner stays in
    control.
    """
    patches: list[Any] = []
    force_l2 = False

    created_track_id: str | None = None
    if plan.create_track is not None:
        created_track_id = plan.create_track.track_id.strip()
        patches.append(
            CreateTrackPatch(
                track_id=created_track_id,
                kind=plan.create_track.kind,  # type: ignore[arg-type]
                title=plan.create_track.title.strip(),
                priority=plan.create_track.priority,
            )
        )
        force_l2 = True

    if plan.new_chunks:
        target_track = (plan.target_track_id or "").strip() or created_track_id
        if not target_track or (
            target_track not in state.tracks and target_track != created_track_id
        ):
            active_tracks = sorted(
                (t for t in state.tracks.values() if t.status == "active"),
                key=lambda t: (
                    0 if t.kind == "review" else (1 if t.kind == "primary_goal" else 2),
                    t.id,
                ),
            )
            target_track = active_tracks[0].id if active_tracks else None

        if target_track is not None:
            drafts: list[ChunkDraft] = []
            new_ids: set[str] = set()
            for nc in plan.new_chunks:
                draft = _to_leaf_draft(nc, origin="offline_replan")
                drafts.append(draft)
                if draft.id:
                    new_ids.add(draft.id)
            valid_ids = set(state.chunks.keys()) | new_ids
            edges = [
                SeriaEdge(
                    before_id=e.before_id.strip(),
                    after_id=e.after_id.strip(),
                    edge_kind=e.edge_kind,
                )
                for e in plan.edges
                if e.before_id.strip() in valid_ids and e.after_id.strip() in valid_ids
            ]
            patches.append(
                AppendChunksPatch(
                    track_id=target_track,
                    chunks=drafts,
                    edges=edges,
                )
            )

    for skip_id in plan.skip_chunk_ids:
        cid = skip_id.strip()
        if cid in state.chunks:
            patches.append(
                TransitionStatusPatch(chunk_id=cid, to_status="skipped")
            )
            force_l2 = True

    if plan.reorder_track_id and plan.reorder_chunk_ids:
        patches.append(
            ReorderChunksPatch(
                track_id=plan.reorder_track_id.strip(),
                ordered_ids=[c.strip() for c in plan.reorder_chunk_ids if c.strip()],
            )
        )

    if not patches:
        return None, False

    req = PatchBatchRequest(
        expected_revision=state.revision,
        actor="offline_replan",
        autonomy_level="L2" if force_l2 else "L3",
        trigger_kind="offline_replan",
        reason=plan.reason.strip(),
        evidence_refs=list(evidence_refs or []),
        patches=patches,
        allow_l2_escalation=True,
        proposal_summary=plan.summary.strip(),
    )
    return req, force_l2


def _compact_replan_context(
    state: SeriaState,
    *,
    space_name: str,
    signals: LearnerStateSignal,
    recent_evidence_lines: list[str] | None,
    methods: list[str],
    max_chars: int = 3200,
) -> str:
    """Budgeted context slice (<= ~2500 tokens) for offline replanning."""
    tracks_lines = [
        f"- {t.id} [{t.kind}/{t.status}/pri={t.priority}] {t.title}"
        for t in sorted(state.tracks.values(), key=lambda x: x.id)
    ]
    near_lines = [
        f"- {c.id} ({c.track_id}, {c.status}, pinned={c.pinned_by_user}, kp={c.kp_refs}): {c.title}"
        for c in sorted(state.chunks.values(), key=lambda x: (x.order_key, x.id))
        if not c.is_composite
        and c.status in ("queued", "ready", "active", "paused", "detoured")
    ][:12]
    far_lines = [
        f"- {c.id} ({c.track_id}, {c.status}): {c.title}"
        for c in sorted(state.chunks.values(), key=lambda x: (x.order_key, x.id))
        if c.is_composite and c.status not in ("completed", "skipped", "archived")
    ][:6]

    parts = [
        f"学习空间：{space_name}",
        f"当前轨道（上限3条）：\n" + ("\n".join(tracks_lines) or "（无）"),
        f"近端未完成单元：\n" + ("\n".join(near_lines) or "（无）"),
        f"远期里程碑：\n" + ("\n".join(far_lines) or "（无）"),
        f"脏标记：{', '.join(state.dirty_flags) or '无'}",
        (
            "Learner State 信号："
            f"lapsed={signals.lapsed_kp_refs}, "
            f"weak_blockers={signals.weak_blocker_kp_refs}, "
            f"newly_mastered={signals.newly_mastered_kp_refs}, "
            f"deadline_shifted={signals.deadline_shifted}"
        ),
        f"可用教学方法（method_hint 只能从这里选）：{', '.join(methods)}",
    ]
    if recent_evidence_lines:
        parts.append(
            "最近关键证据（最多5条）：\n" + "\n".join(recent_evidence_lines[:5])
        )
    text = "\n\n".join(parts)
    if len(text) > max_chars:
        text = text[: max_chars - 3] + "..."
    return text


async def plan_replan_patches(
    state: SeriaState,
    *,
    space_name: str,
    signals: LearnerStateSignal,
    recent_evidence_lines: list[str] | None = None,
    evidence_refs: list[str] | None = None,
    user_id: str | None = None,
    known_methods: Collection[str] | None = None,
) -> tuple[PatchBatchRequest | None, bool]:
    """Call `AIUseCase.SERIA_REPLAN` and Zero-Trust dry-run validate (max 1 retry)."""
    methods = list(known_methods) if known_methods is not None else method_names()
    base_prompt = _compact_replan_context(
        state,
        space_name=space_name,
        signals=signals,
        recent_evidence_lines=recent_evidence_lines,
        methods=methods,
    )
    complaint = ""
    last_exc: SeriaValidationError | None = None

    for _ in range(_MAX_PLANNER_ATTEMPTS):
        plan = await ai_client.generate(
            AIUseCase.SERIA_REPLAN,
            base_prompt + complaint,
            SeriaReplanPlan,
            user_id=user_id,
            prompt_vars={"known_methods": ", ".join(methods)},
        )
        req, force_l2 = build_replan_patch_request(
            state, plan, evidence_refs=evidence_refs
        )
        if req is None:
            return None, False
        try:
            # Dry-run with approved_proposal=force_l2 so hard invariants
            # (cycles, method_hint, payload, terminal immutability, track cap)
            # are strictly verified even for L2 proposals.
            dry_req = req.model_copy(
                update={
                    "approved_proposal": force_l2,
                    "allow_l2_escalation": not force_l2,
                }
            )
            apply_patches(state, dry_req, known_methods=methods)
            return req, force_l2
        except SeriaValidationError as exc:
            last_exc = exc
            complaint = (
                "\n\n上一次离线重规划未通过确定性校验，请修正以下问题后重新输出：\n"
                + _format_violations(exc)
            )

    assert last_exc is not None
    raise last_exc
