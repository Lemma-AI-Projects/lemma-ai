"""Unit tests for Seria P1 context slice, prompt templates, routing, and LLM planners.

Zero database, zero real network calls (`ai_client.generate` is monkeypatched).
"""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock

import pytest

from ai.agents import structured_agent_for
from ai.config import routes_for
from ai.prompts.registry import render_system_prompt
from ai.seria import (
    PlannedEdge,
    PlannedMilestone,
    PlannedNearChunk,
    SeriaExpandPlan,
    SeriaInitPlan,
)
from ai.seria.planner import plan_expand_patches, plan_initial_patches
from ai.types import AIUseCase
from seria import (
    AppendChunksPatch,
    Checkpoint,
    ChunkDraft,
    CompletionSpec,
    CreateTrackPatch,
    PatchBatchRequest,
    PushDetourPatch,
    SeriaEdge,
    SeriaState,
    SeriaValidationError,
    TransitionStatusPatch,
    apply_patches,
    render_seria_slice,
)

KNOWN_METHODS = ("direct_explanation", "socratic")


def _spec(target: str = "答对 2 题") -> CompletionSpec:
    return CompletionSpec(
        rule="evidence_threshold",
        evidence_target=target,
        min_correct_streak=2,
    )


def _good_init_plan() -> SeriaInitPlan:
    return SeriaInitPlan(
        track_title="不定积分冲刺",
        track_priority="high",
        milestones=[
            PlannedMilestone(
                id="M1",
                title="基本积分技巧",
                objective="熟练掌握换元法与分部积分",
                target_outcomes=["独立完成常见不定积分计算"],
                estimated_chunks=3,
            ),
            PlannedMilestone(
                id="M2",
                title="综合应用与证明",
                objective="处理复杂有理函数积分与证明",
                target_outcomes=["应对期末压轴题"],
                estimated_chunks=3,
            ),
        ],
        near_chunks=[
            PlannedNearChunk(
                id="C1",
                parent_milestone_id="M1",
                chunk_kind="concept_intro",
                title="第一类换元法直觉",
                objective="识别凑微分结构",
                method_hint="direct_explanation",
                presentation_kind="terrafly_board",
                completion_spec=_spec("口述 2 个凑微分例子"),
                payload={"key_ideas": ["链式法则逆过程"], "extra_note": "auto-moved"},
            ),
            PlannedNearChunk(
                id="C2",
                parent_milestone_id="M1",
                chunk_kind="guided_practice",
                title="换元法引导练习",
                objective="在支架下完成 3 道经典题",
                method_hint="socratic",
                presentation_kind="terrafly_board",
                completion_spec=_spec("连续答对 2 道换元题"),
            ),
        ],
        edges=[PlannedEdge(before_id="C1", after_id="C2")],
        reason="先建立凑微分直觉再进入引导练习，M2 留到远期惰性展开",
    )


def test_seria_use_cases_have_prompts_agents_and_routes():
    for uc in (AIUseCase.SERIA_INIT, AIUseCase.SERIA_EXPAND):
        rendered = render_system_prompt(uc, {"known_methods": "direct_explanation, socratic"})
        assert "direct_explanation, socratic" in rendered
        assert structured_agent_for(uc) is not None
        assert len(routes_for(uc)) >= 1


def test_render_seria_slice_uninit_active_checkpoint_and_truncation():
    empty = SeriaState(space_id=uuid.uuid4(), user_id=uuid.uuid4(), revision=0)
    block, digest = render_seria_slice(empty)
    assert block == ""
    assert digest == {"initialized": False, "revision": 0}

    # Build a state with active chunk + checkpoint + detour stack + far milestone
    s1 = apply_patches(
        empty,
        PatchBatchRequest(
            expected_revision=0,
            actor="global_agent",
            autonomy_level="L3",
            trigger_kind="init",
            reason="init",
            patches=[
                CreateTrackPatch(track_id="T1", kind="primary_goal", title="主轨"),
                AppendChunksPatch(
                    track_id="T1",
                    chunks=[
                        ChunkDraft(
                            id="M2",
                            chunk_kind="milestone_group",
                            is_composite=True,
                            title="远期阶段二",
                            horizon_tier="far",
                        ),
                        ChunkDraft(
                            id="C1",
                            chunk_kind="reading_session",
                            title="论文精读",
                            objective="读懂定理 2 的推导",
                            method_hint="direct_explanation",
                            presentation_kind="pdf_reader",
                            completion_spec=_spec("读完 3-4 页"),
                        ),
                    ],
                ),
            ],
        ),
        known_methods=KNOWN_METHODS,
    ).new_state

    s2 = apply_patches(
        s1,
        PatchBatchRequest(
            expected_revision=s1.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[
                TransitionStatusPatch(
                    chunk_id="C1",
                    to_status="active",
                    checkpoint=Checkpoint(
                        thread_id="thr_9",
                        step_index=3,
                        surface_state_ref="page:doc_abc",
                        summary="停在第 4 页公式 2.3",
                    ),
                )
            ],
        ),
    ).new_state

    text, dig = render_seria_slice(s2)
    assert "论文精读" in text
    assert "停在第 4 页公式 2.3" in text
    assert "page:doc_abc" in text
    assert "远期阶段二" in text
    assert dig["initialized"] is True
    assert dig["activeChunk"]["id"] == "C1"
    assert dig["activeChunk"]["hasCheckpoint"] is True
    assert dig["truncated"] is False

    # Hard budget cap enforced
    short_text, short_dig = render_seria_slice(s2, max_chars=100)
    assert len(short_text) <= 100
    assert short_dig["truncated"] is True


@pytest.mark.asyncio
async def test_plan_initial_patches_zero_trust_retry_and_sanitization(monkeypatch):
    bad_plan = _good_init_plan()
    bad_plan.near_chunks[0].method_hint = "nonexistent_method"  # triggers V08!
    good_plan = _good_init_plan()

    mock_gen = AsyncMock(side_effect=[bad_plan, good_plan])
    monkeypatch.setattr("ai.seria.planner.ai_client.generate", mock_gen)

    empty = SeriaState(space_id=uuid.uuid4(), user_id=uuid.uuid4(), revision=0)
    req = await plan_initial_patches(
        empty,
        space_name="微积分",
        init_mode="onboarding",
        goal_summary="一个月内不定积分考 95+",
        starting_point="会求导但换元不熟",
        known_methods=KNOWN_METHODS,
    )

    assert mock_gen.await_count == 2
    # Second attempt's prompt received the exact V08 violation feedback
    second_prompt = mock_gen.await_args_list[1].args[1]
    assert "V08_NEAR_HORIZON_CONTRACT" in second_prompt

    # Resulting patch batch applies cleanly & preserves moved extra key
    res = apply_patches(empty, req, known_methods=KNOWN_METHODS)
    assert res.applied is True
    assert res.new_state.chunks["C1"].status == "ready"
    assert res.new_state.chunks["C2"].status == "queued"
    assert res.new_state.chunks["C1"].payload["extra"]["extra_note"] == "auto-moved"
    assert res.new_state.chunks["M2"].horizon_tier == "far"


@pytest.mark.asyncio
async def test_plan_initial_patches_fails_after_two_invalid_attempts(monkeypatch):
    bad_plan = _good_init_plan()
    bad_plan.edges = [
        PlannedEdge(before_id="C1", after_id="C2"),
        PlannedEdge(before_id="C2", after_id="C1"),  # cycle!
    ]
    mock_gen = AsyncMock(side_effect=[bad_plan, bad_plan])
    monkeypatch.setattr("ai.seria.planner.ai_client.generate", mock_gen)

    empty = SeriaState(space_id=uuid.uuid4(), user_id=uuid.uuid4(), revision=0)
    with pytest.raises(SeriaValidationError) as exc_info:
        await plan_initial_patches(
            empty,
            space_name="微积分",
            init_mode="conversation",
            goal_summary="学积分",
            known_methods=KNOWN_METHODS,
        )
    assert mock_gen.await_count == 2
    assert any(v.rule == "V04_DAG_CYCLE" for v in exc_info.value.violations)


@pytest.mark.asyncio
async def test_plan_expand_patches_expands_far_milestone(monkeypatch):
    empty = SeriaState(space_id=uuid.uuid4(), user_id=uuid.uuid4(), revision=0)
    # Seed state with M1 completed and M2 unexpanded far milestone
    mock_init = AsyncMock(return_value=_good_init_plan())
    monkeypatch.setattr("ai.seria.planner.ai_client.generate", mock_init)
    init_req = await plan_initial_patches(
        empty,
        space_name="微积分",
        init_mode="onboarding",
        goal_summary="学积分",
        known_methods=KNOWN_METHODS,
    )
    state = apply_patches(empty, init_req, known_methods=KNOWN_METHODS).new_state

    expand_plan = SeriaExpandPlan(
        milestone_id="M2",
        near_chunks=[
            PlannedNearChunk(
                id="M2_C1",
                parent_milestone_id="M2",
                chunk_kind="concept_intro",
                title="有理函数部分分式拆解",
                objective="掌握分母因式分解后的拆项规则",
                method_hint="direct_explanation",
                completion_spec=_spec("正确拆解 2 个分式"),
            ),
            PlannedNearChunk(
                id="M2_C2",
                parent_milestone_id="M2",
                chunk_kind="mastery_check",
                title="阶段综合测验",
                objective="独立完成 3 道综合积分题",
                method_hint="socratic",
                completion_spec=_spec("3 题全对"),
                payload={"scaffolding_level": "low"},
            ),
        ],
        edges=[PlannedEdge(before_id="M2_C1", after_id="M2_C2")],
        reason="近端余量不足，按最新学情展开 M2",
    )
    monkeypatch.setattr(
        "ai.seria.planner.ai_client.generate", AsyncMock(return_value=expand_plan)
    )

    exp_req = await plan_expand_patches(
        state,
        space_name="微积分",
        learner_state_summary="换元法已掌握",
        known_methods=KNOWN_METHODS,
    )
    res = apply_patches(state, exp_req, known_methods=KNOWN_METHODS)
    assert res.applied is True
    assert res.new_state.chunks["M2"].status == "queued"
    assert res.new_state.chunks["M2_C1"].status == "ready"
    assert res.new_state.chunks["M2_C1"].parent_id == "M2"
    assert res.new_state.chunks["M2_C2"].status == "queued"
