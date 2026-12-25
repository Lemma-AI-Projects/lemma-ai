"""Unit tests for Seria P2 deterministic reaction rules & SERIA_DETOUR planner.

Zero DB, zero network (`ai_client.generate` monkeypatched).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest

from ai.agents import structured_agent_for
from ai.config import routes_for
from ai.prompts.registry import render_system_prompt
from ai.seria import PlannedNearChunk, SeriaDetourPlan
from ai.seria.planner import plan_detour_patches
from ai.types import AIUseCase
from seria import (
    AppendChunksPatch,
    ChunkDraft,
    CompletionSpec,
    CreateTrackPatch,
    EvidenceReactionSignal,
    PatchBatchRequest,
    PushDetourPatch,
    RevisionRecord,
    SeriaEdge,
    SeriaState,
    SetPinPatch,
    TransitionStatusPatch,
    apply_patches,
    evaluate_evidence_reaction,
)

KNOWN_METHODS = ("direct_explanation", "socratic")


def _spec(target: str = "正确辨认 2 组词对") -> CompletionSpec:
    return CompletionSpec(
        rule="evidence_threshold",
        evidence_target=target,
        min_correct_streak=2,
    )


def _active_arabic_state() -> SeriaState:
    s0 = SeriaState(space_id=uuid.uuid4(), user_id=uuid.uuid4(), revision=0)
    s1 = apply_patches(
        s0,
        PatchBatchRequest(
            expected_revision=0,
            actor="global_agent",
            autonomy_level="L3",
            trigger_kind="init",
            reason="init arabic",
            patches=[
                CreateTrackPatch(track_id="T1", kind="primary_goal", title="阿拉伯语词根"),
                AppendChunksPatch(
                    track_id="T1",
                    chunks=[
                        ChunkDraft(
                            id="C1",
                            chunk_kind="guided_practice",
                            title="脱离中文释义认词",
                            objective="直接看词识义",
                            method_hint="socratic",
                            kp_refs=["kp_vowel"],
                            completion_spec=_spec(),
                        ),
                        ChunkDraft(
                            id="C2",
                            chunk_kind="reading_session",
                            title="短句阅读",
                            objective="读懂含词根派生词的短句",
                            method_hint="direct_explanation",
                            kp_refs=["kp_sentence"],
                            completion_spec=_spec("读完 3 句"),
                        ),
                    ],
                    edges=[SeriaEdge(before_id="C1", after_id="C2")],
                ),
            ],
        ),
        known_methods=KNOWN_METHODS,
    ).new_state
    return apply_patches(
        s1,
        PatchBatchRequest(
            expected_revision=s1.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[TransitionStatusPatch(chunk_id="C1", to_status="active")],
        ),
    ).new_state


def test_seria_detour_use_case_registered():
    rendered = render_system_prompt(
        AIUseCase.SERIA_DETOUR, {"known_methods": "direct_explanation, socratic"}
    )
    assert "direct_explanation, socratic" in rendered
    assert structured_agent_for(AIUseCase.SERIA_DETOUR) is not None
    assert len(routes_for(AIUseCase.SERIA_DETOUR)) >= 1


def test_reaction_rules_silence_streak_lapse_cooldown_depth_and_mastered_skip():
    now = datetime(2026, 12, 25, 12, 0, tzinfo=UTC)
    state = _active_arabic_state()

    # 1. UNSETTLED / NONE -> NO_OP
    d_unsettled = evaluate_evidence_reaction(
        state,
        EvidenceReactionSignal(finding="UNSETTLED", kp_ref="kp_vowel"),
        now=now,
    )
    assert d_unsettled.kind == "NO_OP"
    assert d_unsettled.autonomy_level == "L0"

    # 2. Isolated single mistake (STRUGGLE, streak=1) -> NO_OP (never harass)
    d_iso = evaluate_evidence_reaction(
        state,
        EvidenceReactionSignal(
            finding="STRUGGLE", kp_ref="kp_vowel", incorrect_streak=1
        ),
        now=now,
    )
    assert d_iso.kind == "NO_OP"
    assert "isolated_error" in d_iso.reason

    # 3. Sustained STRUGGLE (streak=2) -> TRIGGER_DETOUR (L3)
    d_struggle = evaluate_evidence_reaction(
        state,
        EvidenceReactionSignal(
            finding="STRUGGLE",
            kp_ref="kp_vowel",
            item_label="长短元音",
            incorrect_streak=2,
            evidence_refs=["ev:1", "ev:2"],
        ),
        now=now,
    )
    assert d_struggle.kind == "TRIGGER_DETOUR"
    assert d_struggle.autonomy_level == "L3"
    assert d_struggle.target_chunk_id == "C1"
    assert "kp:kp_vowel" in d_struggle.evidence_refs

    # 4. Cooldown blocks repeat detour for same kp_ref within 15 minutes
    recent_rev = RevisionRecord(
        space_id=state.space_id,
        revision=5,
        actor="global_agent",
        autonomy_level="L3",
        trigger_kind="detour",
        reason="recent detour",
        evidence_refs=["kp:kp_vowel"],
        created_at=now - timedelta(minutes=5),
    )
    d_cool = evaluate_evidence_reaction(
        state,
        EvidenceReactionSignal(
            finding="LAPSE", kp_ref="kp_vowel", item_label="长短元音"
        ),
        recent_revisions=[recent_rev],
        now=now,
    )
    assert d_cool.kind == "NO_OP"
    assert d_cool.reason == "detour_cooldown_active"

    # Even if user explicitly undid that recent detour, respect cooldown!
    undone_rev = recent_rev.model_copy(update={"undone_by_revision": 6})
    d_undone_cool = evaluate_evidence_reaction(
        state,
        EvidenceReactionSignal(finding="LAPSE", kp_ref="kp_vowel"),
        recent_revisions=[undone_rev],
        now=now,
    )
    assert d_undone_cool.kind == "NO_OP"

    # 5. Depth cap (detour depth 2 active) -> NO_OP
    s_d1 = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="global_agent",
            autonomy_level="L3",
            trigger_kind="detour",
            reason="d1",
            patches=[
                PushDetourPatch(
                    target_chunk_id="C1",
                    detour_chunks=[
                        ChunkDraft(
                            id="D1",
                            chunk_kind="contrastive_drill",
                            title="一层补救",
                            objective="obj",
                            completion_spec=_spec(),
                        )
                    ],
                    reason="d1",
                )
            ],
        ),
    ).new_state
    s_d2 = apply_patches(
        s_d1,
        PatchBatchRequest(
            expected_revision=s_d1.revision,
            actor="global_agent",
            autonomy_level="L3",
            trigger_kind="detour",
            reason="d2",
            patches=[
                PushDetourPatch(
                    target_chunk_id="D1",
                    detour_chunks=[
                        ChunkDraft(
                            id="D2",
                            chunk_kind="concept_intro",
                            title="二层补救",
                            objective="obj",
                            completion_spec=_spec(),
                        )
                    ],
                    reason="d2",
                )
            ],
        ),
    ).new_state
    d_cap = evaluate_evidence_reaction(
        s_d2,
        EvidenceReactionSignal(finding="LAPSE", kp_ref="kp_other"),
        now=now,
    )
    assert d_cap.kind == "NO_OP"
    assert "detour_depth_capped" in d_cap.reason

    # 6. NEXT_STEP where upcoming C2 is already mastered (and pinned) -> L2 PROPOSE_SKIP_MASTERED
    state_pinned = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="manual",
            patches=[SetPinPatch(chunk_id="C2", pinned=True)],
        ),
    ).new_state
    d_skip = evaluate_evidence_reaction(
        state_pinned,
        EvidenceReactionSignal(
            finding="NEXT_STEP",
            kp_ref="kp_sentence",
            held_kp_refs=["kp_sentence"],
        ),
        now=now,
    )
    assert d_skip.kind == "PROPOSE_SKIP_MASTERED"
    assert d_skip.autonomy_level == "L2"
    assert d_skip.target_chunk_id == "C2"
    assert d_skip.pinned_protected is True

    # 7. LAPSE when NO active chunk exists -> L2 PROPOSE_REVIEW_INSERT
    state_idle = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="thread_exit",
            patches=[TransitionStatusPatch(chunk_id="C1", to_status="paused")],
        ),
    ).new_state
    d_idle = evaluate_evidence_reaction(
        state_idle,
        EvidenceReactionSignal(finding="LAPSE", kp_ref="kp_vowel", item_label="长短元音"),
        now=now,
    )
    assert d_idle.kind == "PROPOSE_REVIEW_INSERT"
    assert d_idle.autonomy_level == "L2"


@pytest.mark.asyncio
async def test_plan_detour_patches_zero_trust_retry(monkeypatch):
    state = _active_arabic_state()
    bad_plan = SeriaDetourPlan(
        detour_chunks=[
            PlannedNearChunk(
                id="C1",  # collides with existing chunk id!
                chunk_kind="contrastive_drill",
                title="长短元音辨析",
                objective="区分 كِتاب 与 كاتِب",
                method_hint="socratic",
                completion_spec=_spec(),
            )
        ],
        checkpoint_summary="停在第 2 题",
        reason="连续混淆长短元音",
    )
    good_plan = SeriaDetourPlan(
        detour_chunks=[
            PlannedNearChunk(
                id="D1",
                chunk_kind="contrastive_drill",
                title="长短元音辨析",
                objective="区分 كِتاب 与 كاتِب",
                method_hint="socratic",
                completion_spec=_spec(),
                payload={"contrast_pairs": [{"a": "كِتاب", "b": "كاتِب"}]},
            )
        ],
        checkpoint_summary="停在第 2 题",
        reason="连续混淆长短元音",
    )
    mock_gen = AsyncMock(side_effect=[bad_plan, good_plan])
    monkeypatch.setattr("ai.seria.planner.ai_client.generate", mock_gen)

    req = await plan_detour_patches(
        state,
        space_name="阿拉伯语空间",
        target_chunk_id="C1",
        confusion_summary="连续混淆 كِتاب 和 كاتِب",
        kp_ref="kp_vowel",
        evidence_refs=["ev:1"],
        known_methods=KNOWN_METHODS,
    )
    assert mock_gen.await_count == 2
    res = apply_patches(state, req, known_methods=KNOWN_METHODS)
    assert res.applied is True
    assert res.new_state.chunks["C1"].status == "detoured"
    assert res.new_state.chunks["D1"].status == "active"
    assert "kp_vowel" in res.new_state.chunks["D1"].kp_refs
