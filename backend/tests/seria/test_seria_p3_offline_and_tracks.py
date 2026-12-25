"""Pure unit tests for Seria P3: offline precheck, dirty flags, multi-track & replan planner."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest

from ai.seria.planner import build_replan_patch_request, plan_replan_patches
from ai.seria.types import (
    PlannedNearChunk,
    PlannedTrackCreate,
    SeriaReplanPlan,
)
from seria import (
    AppendChunksPatch,
    ChunkDraft,
    CompletionSpec,
    CreateTrackPatch,
    LearnerStateSignal,
    PatchBatchRequest,
    SeriaEdge,
    SeriaState,
    SeriaValidationError,
    TransitionStatusPatch,
    apply_patches,
    evaluate_offline_replan,
    project_for_view,
)


def _seed_state(*, with_far_milestone: bool = True) -> SeriaState:
    base = SeriaState(
        space_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        revision=0,
    )
    chunks = [
        ChunkDraft(
            id="M1",
            chunk_kind="milestone_group",
            is_composite=True,
            title="阶段一：基础认知",
            status="queued",
            origin="milestone",
            horizon_tier="near",
        ),
        ChunkDraft(
            id="C1",
            chunk_kind="concept_intro",
            title="单元一",
            objective="理解核心概念",
            method_hint="direct_explanation",
            horizon_tier="near",
            kp_refs=["kp_1"],
            completion_spec=CompletionSpec(evidence_target="完成概念复述"),
        ),
        ChunkDraft(
            id="C2",
            chunk_kind="guided_practice",
            title="单元二",
            objective="完成基础练习",
            method_hint="socratic",
            horizon_tier="near",
            kp_refs=["kp_2"],
            completion_spec=CompletionSpec(evidence_target="答对2题"),
        ),
    ]
    if with_far_milestone:
        chunks.append(
            ChunkDraft(
                id="M2",
                chunk_kind="milestone_group",
                is_composite=True,
                title="阶段二：进阶应用",
                status="draft",
                origin="milestone",
                horizon_tier="far",
            )
        )
    req = PatchBatchRequest(
        expected_revision=0,
        actor="user",
        autonomy_level="user",
        trigger_kind="init",
        reason="seed",
        patches=[
            CreateTrackPatch(
                track_id="trk_primary",
                kind="primary_goal",
                title="主目标",
                priority="high",
            ),
            AppendChunksPatch(
                track_id="trk_primary",
                chunks=chunks,
                edges=[SeriaEdge(before_id="C1", after_id="C2")],
            ),
        ],
    )
    res = apply_patches(base, req, known_methods=["direct_explanation", "socratic"])
    return res.new_state


def test_precheck_noop_for_idle_clean_grace_and_daily_cap():
    now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    state = _seed_state()
    state.dirty_flags = []
    state.last_activity_at = now - timedelta(minutes=30)

    # 1. Clean state -> NO_OP, zero LLM
    r1 = evaluate_offline_replan(state, now=now)
    assert r1.decision == "NO_OP"
    assert r1.reason == "clean_state"
    assert r1.clear_dirty_flags is False

    # 2. Recently active (<5 min) -> NO_OP, preserve dirty flags
    state.dirty_flags = ["thread_exited"]
    state.last_activity_at = now - timedelta(minutes=2)
    r2 = evaluate_offline_replan(state, now=now)
    assert r2.decision == "NO_OP"
    assert r2.reason == "user_recently_active"
    assert r2.clear_dirty_flags is False

    # 3. Past grace window with healthy near horizon (>=2) -> NO_OP & clear stale flags
    state.last_activity_at = now - timedelta(minutes=10)
    r3 = evaluate_offline_replan(state, now=now)
    assert r3.decision == "NO_OP"
    assert r3.reason == "near_horizon_sufficient"
    assert r3.clear_dirty_flags is True

    # 4. Daily cap reached -> NO_OP even with LAPSE signal
    r4 = evaluate_offline_replan(
        state,
        signals=LearnerStateSignal(lapsed_kp_refs=["kp_1"]),
        replan_count_today=2,
        now=now,
    )
    assert r4.decision == "NO_OP"
    assert r4.reason == "daily_cap_reached"


def test_completing_chunk_marks_horizon_low_and_triggers_expand():
    now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    state = _seed_state(with_far_milestone=True)

    # Activate C1 -> complete C1: only 1 near leaf (C2) remains and M2 is unexpanded
    r_act = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[TransitionStatusPatch(chunk_id="C1", to_status="active")],
        ),
        now=now - timedelta(minutes=20),
    )
    r_done = apply_patches(
        r_act.new_state,
        PatchBatchRequest(
            expected_revision=r_act.new_state.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[TransitionStatusPatch(chunk_id="C1", to_status="completed")],
        ),
        now=now - timedelta(minutes=10),
    )
    assert "horizon_low" in r_done.new_state.dirty_flags

    pre = evaluate_offline_replan(r_done.new_state, now=now)
    assert pre.decision == "EXPAND"
    assert "trk_primary" in pre.target_track_ids


def test_multi_track_cap_and_grid_canvas_projections():
    state = _seed_state(with_far_milestone=True)

    # Add exploration + review tracks (total 3 active tracks -> allowed)
    r2 = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="manual",
            reason="add secondary tracks",
            patches=[
                CreateTrackPatch(
                    track_id="trk_exp", kind="exploration", title="自由探索轨"
                ),
                CreateTrackPatch(
                    track_id="trk_rev", kind="review", title="薄弱项复习轨"
                ),
                AppendChunksPatch(
                    track_id="trk_exp",
                    chunks=[
                        ChunkDraft(
                            id="E1",
                            chunk_kind="concept_intro",
                            title="几何直觉支线",
                            objective="探索几何意义",
                            origin="user_branch",
                            method_hint="direct_explanation",
                            completion_spec=CompletionSpec(evidence_target="写下总结"),
                        )
                    ],
                ),
            ],
        ),
        known_methods=["direct_explanation", "socratic"],
    )
    s3 = r2.new_state
    assert len(s3.tracks) == 3

    # 4th track must fail V11_TRACK_LIMIT_EXCEEDED
    with pytest.raises(SeriaValidationError) as exc_info:
        apply_patches(
            s3,
            PatchBatchRequest(
                expected_revision=s3.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="manual",
                patches=[
                    CreateTrackPatch(
                        track_id="trk_fourth", kind="exploration", title="超限轨道"
                    )
                ],
            ),
        )
    assert any(v.rule == "V11_TRACK_LIMIT" for v in exc_info.value.violations)

    # Grid & Canvas projections include rich track summaries and per-orientation trackIds
    grid = project_for_view(s3, "grid", pending_proposals_count=1)
    assert len(grid["tracks"]) == 3
    assert grid["orientations"]["goal"]["trackIds"] == ["trk_primary"]
    assert grid["orientations"]["exploration"]["trackIds"] == ["trk_exp"]
    assert grid["orientations"]["reflection"]["trackIds"] == ["trk_rev"]
    assert grid["pendingProposalsCount"] == 1

    # Activate and complete C1 so canvas projection shows immutable node
    s4 = apply_patches(
        s3,
        PatchBatchRequest(
            expected_revision=s3.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[
                TransitionStatusPatch(chunk_id="C1", to_status="active"),
                TransitionStatusPatch(chunk_id="C1", to_status="completed"),
            ],
        ),
    ).new_state
    canvas = project_for_view(s4, "canvas")
    assert len(canvas["tracks"]) == 3
    assert any(n["id"] == "C1" and n["trackKind"] == "primary_goal" for n in canvas["nodes"])


@pytest.mark.asyncio
async def test_plan_replan_patches_zero_trust_retry_and_l2_force():
    state = _seed_state(with_far_milestone=False)
    bad_plan = SeriaReplanPlan(
        summary="补充巩固单元",
        reason="检测到遗忘回退",
        target_track_id="trk_primary",
        new_chunks=[
            PlannedNearChunk(
                id="R1",
                chunk_kind="contrastive_drill",
                title="复习辨析",
                objective="重新巩固核心区分",
                method_hint="nonexistent_method",
                completion_spec=CompletionSpec(evidence_target="答对2题"),
            )
        ],
    )
    good_plan = SeriaReplanPlan(
        summary="新建复习轨并跳过已掌握单元",
        reason="kp_1 遗忘回退且 kp_2 已掌握",
        create_track=PlannedTrackCreate(
            track_id="trk_review", kind="review", title="巩固复习轨"
        ),
        target_track_id="trk_review",
        new_chunks=[
            PlannedNearChunk(
                id="R1",
                chunk_kind="contrastive_drill",
                title="复习辨析",
                objective="重新巩固 kp_1",
                method_hint="socratic",
                completion_spec=CompletionSpec(evidence_target="答对2题"),
            )
        ],
        skip_chunk_ids=["C2"],
    )

    mock_gen = AsyncMock(side_effect=[bad_plan, good_plan])
    with patch("ai.seria.planner.ai_client.generate", mock_gen):
        req, force_l2 = await plan_replan_patches(
            state,
            space_name="微积分空间",
            signals=LearnerStateSignal(
                lapsed_kp_refs=["kp_1"], newly_mastered_kp_refs=["kp_2"]
            ),
            known_methods=["direct_explanation", "socratic"],
        )

    assert mock_gen.await_count == 2
    assert req is not None
    assert force_l2 is True
    assert req.actor == "offline_replan"
    assert req.trigger_kind == "offline_replan"
    assert any(p.op == "create_track" for p in req.patches)
    assert any(p.op == "transition_status" and p.to_status == "skipped" for p in req.patches)

    # Empty plan cleanly returns (None, False)
    empty_req, empty_l2 = build_replan_patch_request(
        state,
        SeriaReplanPlan(summary="无需调整", reason="当前序列已贴合状态"),
    )
    assert empty_req is None and empty_l2 is False
