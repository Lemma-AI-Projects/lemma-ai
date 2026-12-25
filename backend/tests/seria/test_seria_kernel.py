"""Pure deterministic unit & scenario tests for `backend/seria/` (zero DB, zero LLM).

Covers:
1. Dependency boundary iron law (AST scan: `seria/` never imports `ai/` or LLM SDKs).
2. All 12 Zero-Trust deterministic invariants (V01–V12).
3. Detour stack push, multi-step detours, nested detours, and auto-rebound.
4. Reversible L3 undo & refusal on already-completed/already-undone revisions.
5. Rolling Horizon gap detection, Ready Frontier, 3-view projections, and offline precheck.
6. Both end-to-end design walkthroughs:
   - Scenario A: Calculus Indefinite Integrals (offline expand, flow, PDF checkpoint & resume)
   - Scenario B: Arabic Root `ك-ت-ب` (init, two real-time detours with auto-return, archive, M2 expand)
"""

from __future__ import annotations

import ast
import pathlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest

from seria import (
    AppendChunksPatch,
    ArchiveMilestonePatch,
    Checkpoint,
    ChunkDraft,
    ChunkMetaUpdate,
    CompletionSpec,
    CreateTrackPatch,
    InsertAfterPatch,
    LearnerStateSignal,
    PatchBatchRequest,
    PushDetourPatch,
    ReorderChunksPatch,
    SeriaEdge,
    SeriaState,
    SeriaValidationError,
    SetPinPatch,
    StaleRevisionError,
    TransitionStatusPatch,
    UndoNotAllowedError,
    UpdateChunkMetaPatch,
    apply_patches,
    build_undo_request,
    compute_ready_frontier,
    detour_stack,
    evaluate_offline_replan,
    project_for_view,
    rolling_horizon_status,
)

KNOWN_METHODS = ("direct_explanation", "socratic")


def _empty_state() -> SeriaState:
    return SeriaState(space_id=uuid.uuid4(), user_id=uuid.uuid4(), revision=0)


def _spec(target: str = "通过 2 道检核题") -> CompletionSpec:
    return CompletionSpec(
        rule="evidence_threshold",
        evidence_target=target,
        min_correct_streak=2,
    )


def _leaf(
    cid: str,
    title: str,
    *,
    kind: str = "concept_intro",
    objective: str = "掌握核心概念",
    method_hint: str | None = "direct_explanation",
    presentation_kind: str = "terrafly_board",
    horizon_tier: str = "near",
    kp_refs: list[str] | None = None,
    source_refs: list[str] | None = None,
    payload: dict | None = None,
    pinned: bool = False,
) -> ChunkDraft:
    return ChunkDraft(
        id=cid,
        chunk_kind=kind,  # type: ignore[arg-type]
        title=title,
        objective=objective,
        method_hint=method_hint,
        presentation_kind=presentation_kind,  # type: ignore[arg-type]
        horizon_tier=horizon_tier,  # type: ignore[arg-type]
        kp_refs=kp_refs or [],
        source_refs=source_refs or [],
        completion_spec=_spec() if horizon_tier == "near" and kind != "meta_empty" else None,
        payload=payload or {},
        pinned_by_user=pinned,
    )


def _bootstrap_three_chunk_state() -> SeriaState:
    """Create primary track `T1` with sequential `C1 -> C2 -> C3`."""
    s0 = _empty_state()
    res = apply_patches(
        s0,
        PatchBatchRequest(
            expected_revision=0,
            actor="global_agent",
            autonomy_level="L3",
            trigger_kind="init",
            reason="init primary sequence",
            patches=[
                CreateTrackPatch(
                    track_id="T1", kind="primary_goal", title="主目标轨道", priority="high"
                ),
                AppendChunksPatch(
                    track_id="T1",
                    chunks=[
                        _leaf("C1", "第一步", kp_refs=["kp_1"]),
                        _leaf("C2", "第二步", kp_refs=["kp_2"]),
                        _leaf("C3", "第三步", kp_refs=["kp_3"]),
                    ],
                    edges=[
                        SeriaEdge(before_id="C1", after_id="C2"),
                        SeriaEdge(before_id="C2", after_id="C3"),
                    ],
                ),
            ],
        ),
        known_methods=KNOWN_METHODS,
    )
    assert res.applied is True
    assert res.new_state.chunks["C1"].status == "ready"
    assert res.new_state.chunks["C2"].status == "queued"
    assert res.new_state.chunks["C3"].status == "queued"
    return res.new_state


# =============================================================================
# 1. Architectural Boundary: zero LLM / ai imports in backend/seria/
# =============================================================================


def test_seria_package_has_zero_ai_or_llm_imports():
    seria_dir = pathlib.Path(__file__).resolve().parents[2] / "seria"
    forbidden_roots = {"ai", "global_agent", "openai", "anthropic", "google", "pydantic_ai"}
    offenders: list[str] = []

    for py_file in seria_dir.rglob("*.py"):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    root = alias.name.split(".")[0]
                    if root in forbidden_roots:
                        offenders.append(f"{py_file.name}: import {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                root = node.module.split(".")[0]
                if root in forbidden_roots:
                    offenders.append(f"{py_file.name}: from {node.module}")

    assert offenders == [], f"seria kernel violated zero-LLM boundary: {offenders}"


# =============================================================================
# 2. All 12 Zero-Trust Invariants (V01 - V12)
# =============================================================================


def test_v01_stale_revision_rejected():
    state = _bootstrap_three_chunk_state()
    with pytest.raises(StaleRevisionError) as exc_info:
        apply_patches(
            state,
            PatchBatchRequest(
                expected_revision=0,  # stale: state is rev 1
                actor="user",
                autonomy_level="user",
                trigger_kind="manual",
                patches=[SetPinPatch(chunk_id="C1", pinned=True)],
            ),
        )
    assert exc_info.value.status_code == 409
    assert exc_info.value.code == "stale_revision"


def test_v02_terminal_chunks_are_immutable():
    state = _bootstrap_three_chunk_state()
    state = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[
                TransitionStatusPatch(chunk_id="C1", to_status="active"),
                TransitionStatusPatch(chunk_id="C1", to_status="completed"),
            ],
        ),
    ).new_state
    assert state.chunks["C1"].status == "completed"
    assert state.chunks["C2"].status == "ready"

    # Attempting to edit title of completed C1 -> V02
    with pytest.raises(SeriaValidationError) as exc_info:
        apply_patches(
            state,
            PatchBatchRequest(
                expected_revision=state.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="manual",
                patches=[
                    UpdateChunkMetaPatch(
                        chunk_id="C1", patch_fields=ChunkMetaUpdate(title="改写历史")
                    )
                ],
            ),
        )
    assert any(v.rule == "V02_TERMINAL_IMMUTABLE" for v in exc_info.value.violations)

    # Attempting to reorder completed C1 -> V02
    with pytest.raises(SeriaValidationError) as exc_info2:
        apply_patches(
            state,
            PatchBatchRequest(
                expected_revision=state.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="manual",
                patches=[ReorderChunksPatch(track_id="T1", ordered_ids=["C2", "C1"])],
            ),
        )
    assert any(v.rule == "V02_TERMINAL_IMMUTABLE" for v in exc_info2.value.violations)

    # Attempting to overwrite checkpoint on completed C1 -> V02
    with pytest.raises(SeriaValidationError) as exc_info3:
        apply_patches(
            state,
            PatchBatchRequest(
                expected_revision=state.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="transition",
                patches=[
                    TransitionStatusPatch(
                        chunk_id="C1",
                        to_status="completed",
                        checkpoint=Checkpoint(summary="tamper"),
                    )
                ],
            ),
        )
    assert any(v.rule == "V02_TERMINAL_IMMUTABLE" for v in exc_info3.value.violations)


def test_v03_illegal_fsm_transition_and_unmet_prereq():
    state = _bootstrap_three_chunk_state()

    # Cannot jump queued -> active (C2 is queued behind C1)
    with pytest.raises(SeriaValidationError) as exc_info:
        apply_patches(
            state,
            PatchBatchRequest(
                expected_revision=state.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="transition",
                patches=[TransitionStatusPatch(chunk_id="C2", to_status="active")],
            ),
        )
    assert any(v.rule == "V03_ILLEGAL_TRANSITION" for v in exc_info.value.violations)


def test_v04_dag_cycle_rejected():
    state = _bootstrap_three_chunk_state()
    with pytest.raises(SeriaValidationError) as exc_info:
        apply_patches(
            state,
            PatchBatchRequest(
                expected_revision=state.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="manual",
                patches=[
                    AppendChunksPatch(
                        track_id="T1",
                        chunks=[_leaf("C4", "第四步")],
                        edges=[
                            SeriaEdge(before_id="C3", after_id="C4"),
                            SeriaEdge(before_id="C4", after_id="C1"),  # closes cycle
                        ],
                    )
                ],
            ),
            known_methods=KNOWN_METHODS,
        )
    assert any(v.rule == "V04_DAG_CYCLE" for v in exc_info.value.violations)


def test_v05_tree_depth_and_leaf_as_parent_rejected():
    s0 = _empty_state()
    s1 = apply_patches(
        s0,
        PatchBatchRequest(
            expected_revision=0,
            actor="user",
            autonomy_level="user",
            trigger_kind="init",
            patches=[
                CreateTrackPatch(track_id="T1", kind="primary_goal", title="主轨道"),
                AppendChunksPatch(
                    track_id="T1",
                    chunks=[
                        ChunkDraft(
                            id="M1",
                            chunk_kind="milestone_group",
                            is_composite=True,
                            title="阶段一",
                            horizon_tier="far",
                        )
                    ],
                ),
            ],
        ),
    ).new_state

    # Depth 2 (child of composite M1) succeeds
    s2 = apply_patches(
        s1,
        PatchBatchRequest(
            expected_revision=s1.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="manual",
            patches=[
                AppendChunksPatch(
                    track_id="T1",
                    parent_id="M1",
                    chunks=[_leaf("C1", "子项")],
                )
            ],
        ),
        known_methods=KNOWN_METHODS,
    ).new_state
    assert s2.chunks["C1"].parent_id == "M1"

    # Leaf C1 cannot be parent -> V05
    with pytest.raises(SeriaValidationError) as exc_info:
        apply_patches(
            s2,
            PatchBatchRequest(
                expected_revision=s2.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="manual",
                patches=[
                    AppendChunksPatch(
                        track_id="T1",
                        parent_id="C1",
                        chunks=[_leaf("C1_sub", "非法三层")],
                    )
                ],
            ),
            known_methods=KNOWN_METHODS,
        )
    assert any(v.rule == "V05_TREE_DEPTH_EXCEEDED" for v in exc_info.value.violations)

    # Composite inside composite + leaf = depth 3 rejected -> V05
    s2_nested_comp = apply_patches(
        s1,
        PatchBatchRequest(
            expected_revision=s1.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="manual",
            patches=[
                AppendChunksPatch(
                    track_id="T1",
                    parent_id="M1",
                    chunks=[
                        ChunkDraft(
                            id="M1_inner",
                            chunk_kind="milestone_group",
                            is_composite=True,
                            title="二层容器",
                            horizon_tier="far",
                        )
                    ],
                )
            ],
        ),
    ).new_state
    with pytest.raises(SeriaValidationError) as exc_depth:
        apply_patches(
            s2_nested_comp,
            PatchBatchRequest(
                expected_revision=s2_nested_comp.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="manual",
                patches=[
                    AppendChunksPatch(
                        track_id="T1",
                        parent_id="M1_inner",
                        chunks=[_leaf("C_deep", "三层叶子")],
                    )
                ],
            ),
            known_methods=KNOWN_METHODS,
        )
    assert any(v.rule == "V05_TREE_DEPTH_EXCEEDED" for v in exc_depth.value.violations)


def test_v06_single_active_leaf_and_max_detour_depth_2():
    s0 = _empty_state()
    # Two independent ready chunks C1 and C2
    s1 = apply_patches(
        s0,
        PatchBatchRequest(
            expected_revision=0,
            actor="user",
            autonomy_level="user",
            trigger_kind="init",
            patches=[
                CreateTrackPatch(track_id="T1", kind="primary_goal", title="主轨"),
                AppendChunksPatch(
                    track_id="T1",
                    chunks=[_leaf("C1", "A"), _leaf("C2", "B")],
                ),
            ],
        ),
        known_methods=KNOWN_METHODS,
    ).new_state

    # Activating both C1 and C2 simultaneously on same thread -> V06
    with pytest.raises(SeriaValidationError) as exc_active:
        apply_patches(
            s1,
            PatchBatchRequest(
                expected_revision=s1.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="transition",
                patches=[
                    TransitionStatusPatch(chunk_id="C1", to_status="active", thread_id="thr_1"),
                    TransitionStatusPatch(chunk_id="C2", to_status="active", thread_id="thr_1"),
                ],
            ),
        )
    assert any(
        v.rule == "V06_ACTIVE_AND_DETOUR_LIMITS" for v in exc_active.value.violations
    )

    # Activate C1 -> push D1 (depth 1) -> push D2 (depth 2) -> push D3 (depth 3 REJECTED)
    s2 = apply_patches(
        s1,
        PatchBatchRequest(
            expected_revision=s1.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[TransitionStatusPatch(chunk_id="C1", to_status="active")],
        ),
    ).new_state
    s3 = apply_patches(
        s2,
        PatchBatchRequest(
            expected_revision=s2.revision,
            actor="global_agent",
            autonomy_level="L3",
            trigger_kind="detour",
            reason="补救先修 1",
            patches=[
                PushDetourPatch(
                    target_chunk_id="C1",
                    detour_chunks=[_leaf("D1", "一层绕路", kind="contrastive_drill")],
                    reason="混淆",
                )
            ],
        ),
        known_methods=KNOWN_METHODS,
    ).new_state
    s4 = apply_patches(
        s3,
        PatchBatchRequest(
            expected_revision=s3.revision,
            actor="global_agent",
            autonomy_level="L3",
            trigger_kind="detour",
            reason="补救先修 2",
            patches=[
                PushDetourPatch(
                    target_chunk_id="D1",
                    detour_chunks=[_leaf("D2", "二层绕路", kind="concept_intro")],
                    reason="基础概念也不清",
                )
            ],
        ),
        known_methods=KNOWN_METHODS,
    ).new_state
    assert detour_stack(s4) == ["C1", "D1", "D2"]

    with pytest.raises(SeriaValidationError) as exc_depth:
        apply_patches(
            s4,
            PatchBatchRequest(
                expected_revision=s4.revision,
                actor="global_agent",
                autonomy_level="L3",
                trigger_kind="detour",
                reason="三层绕路",
                patches=[
                    PushDetourPatch(
                        target_chunk_id="D2",
                        detour_chunks=[_leaf("D3", "非法三层")],
                        reason="too deep",
                    )
                ],
            ),
            known_methods=KNOWN_METHODS,
        )
    assert any(
        v.rule == "V06_ACTIVE_AND_DETOUR_LIMITS" for v in exc_depth.value.violations
    )


def test_v07_pinned_protection_and_l2_escalation():
    state = _bootstrap_three_chunk_state()
    # Non-user cannot set pin
    with pytest.raises(SeriaValidationError):
        apply_patches(
            state,
            PatchBatchRequest(
                expected_revision=state.revision,
                actor="global_agent",
                autonomy_level="L3",
                trigger_kind="offline_replan",
                reason="try pin",
                patches=[SetPinPatch(chunk_id="C2", pinned=True)],
            ),
        )

    # User pins C2
    state = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="manual",
            patches=[SetPinPatch(chunk_id="C2", pinned=True)],
        ),
    ).new_state
    assert state.chunks["C2"].pinned_by_user is True

    # Autonomous agent tries to reorder pinned C2 with allow_l2_escalation=True -> Proposal!
    res = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="global_agent",
            autonomy_level="L3",
            trigger_kind="offline_replan",
            reason="想把 C3 提到 C2 前面",
            patches=[ReorderChunksPatch(track_id="T1", ordered_ids=["C3", "C2"])],
            allow_l2_escalation=True,
        ),
        known_methods=KNOWN_METHODS,
    )
    assert res.applied is False
    assert res.escalated_to_proposal is True
    assert res.proposal_draft is not None
    assert any("V07_PINNED_PROTECTED" in r for r in res.proposal_draft.escalation_reasons)
    assert res.new_state.revision == state.revision  # untouched!


def test_v08_and_v09_near_contract_method_registry_and_payload():
    state = _bootstrap_three_chunk_state()

    # Unknown method_hint rejected when known_methods supplied
    with pytest.raises(SeriaValidationError) as exc_method:
        apply_patches(
            state,
            PatchBatchRequest(
                expected_revision=state.revision,
                actor="global_agent",
                autonomy_level="L3",
                trigger_kind="offline_replan",
                reason="bad method",
                patches=[
                    AppendChunksPatch(
                        track_id="T1",
                        chunks=[_leaf("C4", "坏方法", method_hint="hallucinated_method")],
                    )
                ],
            ),
            known_methods=KNOWN_METHODS,
        )
    assert any(
        v.rule == "V08_NEAR_HORIZON_CONTRACT" for v in exc_method.value.violations
    )

    # Missing objective & completion_spec on near leaf -> V08
    with pytest.raises(SeriaValidationError) as exc_contract:
        apply_patches(
            state,
            PatchBatchRequest(
                expected_revision=state.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="manual",
                patches=[
                    AppendChunksPatch(
                        track_id="T1",
                        chunks=[
                            ChunkDraft(
                                id="C_bad",
                                chunk_kind="guided_practice",
                                title="缺字段",
                                objective="",
                                completion_spec=None,
                            )
                        ],
                    )
                ],
            ),
            known_methods=KNOWN_METHODS,
        )
    assert any(
        v.rule == "V08_NEAR_HORIZON_CONTRACT" for v in exc_contract.value.violations
    )

    # Malformed payload (unknown top-level key outside `extra`) -> V09
    with pytest.raises(SeriaValidationError) as exc_payload:
        apply_patches(
            state,
            PatchBatchRequest(
                expected_revision=state.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="manual",
                patches=[
                    AppendChunksPatch(
                        track_id="T1",
                        chunks=[
                            _leaf(
                                "C_bad_p",
                                "坏载荷",
                                kind="contrastive_drill",
                                payload={"unexpected_top_key": 123},
                            )
                        ],
                    )
                ],
            ),
            known_methods=KNOWN_METHODS,
        )
    assert any(v.rule == "V09_PAYLOAD_SCHEMA" for v in exc_payload.value.violations)

    # Valid payload using `extra` escape hatch succeeds
    ok = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="manual",
            patches=[
                AppendChunksPatch(
                    track_id="T1",
                    chunks=[
                        _leaf(
                            "C_ok_p",
                            "合规载荷",
                            kind="contrastive_drill",
                            payload={
                                "contrast_pairs": [{"a": "كِتاب", "b": "كاتِب"}],
                                "extra": {"root": "ك-ت-ب"},
                            },
                        )
                    ],
                )
            ],
        ),
        known_methods=KNOWN_METHODS,
    )
    assert ok.applied is True


def test_v10_churn_guard_escalates_l2_but_never_escalates_hard_errors():
    state = _bootstrap_three_chunk_state()

    # Touching 5 near-horizon chunks autonomously -> escalates to L2
    five_chunks = [_leaf(f"N{i}", f"新增 {i}") for i in range(1, 6)]
    res = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="offline_replan",
            autonomy_level="L3",
            trigger_kind="offline_replan",
            reason="大规模重排",
            patches=[AppendChunksPatch(track_id="T1", chunks=five_chunks)],
            allow_l2_escalation=True,
        ),
        known_methods=KNOWN_METHODS,
    )
    assert res.applied is False
    assert res.escalated_to_proposal is True
    assert any("V10_CHURN_LIMIT" in r for r in res.proposal_draft.escalation_reasons)

    # If the over-churn batch ALSO has a DAG cycle (hard error), MUST raise 422, NOT propose!
    with pytest.raises(SeriaValidationError) as exc_hard:
        apply_patches(
            state,
            PatchBatchRequest(
                expected_revision=state.revision,
                actor="offline_replan",
                autonomy_level="L3",
                trigger_kind="offline_replan",
                reason="带环的大规模重排",
                patches=[
                    AppendChunksPatch(
                        track_id="T1",
                        chunks=five_chunks,
                        edges=[
                            SeriaEdge(before_id="N1", after_id="N2"),
                            SeriaEdge(before_id="N2", after_id="N1"),
                        ],
                    )
                ],
                allow_l2_escalation=True,
            ),
            known_methods=KNOWN_METHODS,
        )
    assert any(v.rule == "V04_DAG_CYCLE" for v in exc_hard.value.violations)


def test_v11_track_cap_and_v12_missing_reason():
    state = _bootstrap_three_chunk_state()

    # V12: non-user missing reason rejected
    with pytest.raises(SeriaValidationError) as exc_reason:
        apply_patches(
            state,
            PatchBatchRequest(
                expected_revision=state.revision,
                actor="global_agent",
                autonomy_level="L3",
                trigger_kind="offline_replan",
                reason="   ",
                patches=[AppendChunksPatch(track_id="T1", chunks=[_leaf("C4", "新块")])],
            ),
            known_methods=KNOWN_METHODS,
        )
    assert any(v.rule == "V12_MISSING_REASON" for v in exc_reason.value.violations)

    # V11: autonomous creation of a 2nd track escalates to L2
    esc = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="global_agent",
            autonomy_level="L3",
            trigger_kind="state_event",
            reason="建议开辟探索轨道",
            patches=[CreateTrackPatch(track_id="T2", kind="exploration", title="探索")],
            allow_l2_escalation=True,
        ),
    )
    assert esc.escalated_to_proposal is True

    # User creates T2 and T3 (total 3 active tracks OK), 4th rejected -> V11
    state = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="manual",
            patches=[
                CreateTrackPatch(track_id="T2", kind="exploration", title="探索轨"),
                CreateTrackPatch(track_id="T3", kind="review", title="复习轨"),
            ],
        ),
    ).new_state
    with pytest.raises(SeriaValidationError) as exc_cap:
        apply_patches(
            state,
            PatchBatchRequest(
                expected_revision=state.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="manual",
                patches=[CreateTrackPatch(track_id="T4", kind="exploration", title="超限")],
            ),
        )
    assert any(v.rule == "V11_TRACK_LIMIT" for v in exc_cap.value.violations)


# =============================================================================
# 3. Reversible L3 Undo & Multi-Step Detour Auto-Rebound
# =============================================================================


def test_l3_detour_undo_rebounds_target_and_refuses_after_completion():
    state = _bootstrap_three_chunk_state()
    state = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[TransitionStatusPatch(chunk_id="C1", to_status="active")],
        ),
    ).new_state

    # Push a 2-step L3 detour onto C1
    push_res = apply_patches(
        state,
        PatchBatchRequest(
            expected_revision=state.revision,
            actor="global_agent",
            autonomy_level="L3",
            trigger_kind="detour",
            reason="临时插入两步补救",
            patches=[
                PushDetourPatch(
                    target_chunk_id="C1",
                    detour_chunks=[
                        _leaf("D1", "补救一", kind="contrastive_drill"),
                        _leaf("D2", "补救二", kind="guided_practice"),
                    ],
                    reason="先区分再练习",
                )
            ],
        ),
        known_methods=KNOWN_METHODS,
    )
    s_detoured = push_res.new_state
    assert s_detoured.chunks["C1"].status == "detoured"
    assert s_detoured.chunks["D1"].status == "active"
    assert s_detoured.chunks["D2"].status == "queued"

    # Undo immediately -> skips D1 & D2 and auto-rebounds C1 -> active!
    undo_req = build_undo_request(s_detoured, push_res.revision_record)
    undo_res = apply_patches(s_detoured, undo_req, known_methods=KNOWN_METHODS)
    assert undo_res.applied is True
    assert undo_res.new_state.chunks["D1"].status == "skipped"
    assert undo_res.new_state.chunks["D2"].status == "skipped"
    assert undo_res.new_state.chunks["C1"].status == "active"
    assert undo_res.auto_returned_chunk_id == "C1"

    # If D1 had already been completed, undo MUST be refused
    s_done_d1 = apply_patches(
        s_detoured,
        PatchBatchRequest(
            expected_revision=s_detoured.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[TransitionStatusPatch(chunk_id="D1", to_status="completed")],
        ),
    ).new_state
    assert s_done_d1.chunks["D2"].status == "ready"
    assert s_done_d1.chunks["C1"].status == "detoured"  # waiting for D2
    with pytest.raises(UndoNotAllowedError):
        build_undo_request(s_done_d1, push_res.revision_record)


# =============================================================================
# 4. Offline Precheck Gate (NO_OP / EXPAND / REPLAN)
# =============================================================================


def test_offline_precheck_decisions():
    now = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    state = _bootstrap_three_chunk_state()

    # Clean state -> NO_OP
    assert evaluate_offline_replan(state, now=now).decision == "NO_OP"

    # Recently active -> NO_OP even with dirty flags
    state_recent = state.copy_deep()
    state_recent.dirty_flags = ["thread_exited"]
    state_recent.last_activity_at = now - timedelta(minutes=2)
    r_recent = evaluate_offline_replan(state_recent, now=now)
    assert r_recent.decision == "NO_OP"
    assert r_recent.reason == "user_recently_active"

    # Daily cap reached -> NO_OP
    state_old = state.copy_deep()
    state_old.dirty_flags = ["state_changed"]
    state_old.last_activity_at = now - timedelta(hours=2)
    r_cap = evaluate_offline_replan(state_old, replan_count_today=2, now=now)
    assert r_cap.decision == "NO_OP"
    assert r_cap.reason == "daily_cap_reached"

    # Only thread_exited with >=2 near chunks healthy -> NO_OP + clear dirty flags
    r_healthy = evaluate_offline_replan(state_old, now=now)
    assert r_healthy.decision == "NO_OP"
    assert r_healthy.clear_dirty_flags is True

    # LAPSE signal -> REPLAN
    r_lapse = evaluate_offline_replan(
        state_old,
        signals=LearnerStateSignal(lapsed_kp_refs=["kp_1"]),
        now=now,
    )
    assert r_lapse.decision == "REPLAN"
    assert "lapse" in r_lapse.reason

    # Newly mastered KP overlapping upcoming chunk -> REPLAN
    r_master = evaluate_offline_replan(
        state_old,
        signals=LearnerStateSignal(newly_mastered_kp_refs=["kp_2"]),
        now=now,
    )
    assert r_master.decision == "REPLAN"
    assert r_master.reason == "upcoming_chunks_already_mastered"


# =============================================================================
# 5. End-to-End Walkthrough A: Calculus Indefinite Integrals
# =============================================================================


def test_walkthrough_a_calculus_indefinite_integrals():
    s = _empty_state()

    # Offline expand: C1 (guided_practice) -> C2 (3D concept_intro) -> C3 (PDF reading)
    res_init = apply_patches(
        s,
        PatchBatchRequest(
            expected_revision=0,
            actor="offline_replan",
            autonomy_level="L3",
            trigger_kind="init",
            reason="为不定积分准备近端三步序列",
            patches=[
                CreateTrackPatch(
                    track_id="trk_calc",
                    kind="primary_goal",
                    title="微积分期末冲刺 ≥95",
                    priority="high",
                ),
                AppendChunksPatch(
                    track_id="trk_calc",
                    chunks=[
                        _leaf(
                            "C1",
                            "复习换元积分同类题",
                            kind="guided_practice",
                            method_hint="socratic",
                            presentation_kind="terrafly_board",
                            kp_refs=["kp_sub_integral"],
                        ),
                        _leaf(
                            "C2",
                            "不定积分几何意义 3D 演示",
                            kind="concept_intro",
                            method_hint="direct_explanation",
                            presentation_kind="terrafly_board",
                            kp_refs=["kp_antideriv_geom"],
                        ),
                        _leaf(
                            "C3",
                            "论文不定积分核心段精读",
                            kind="reading_session",
                            method_hint="direct_explanation",
                            presentation_kind="pdf_reader",
                            source_refs=["paper_int.pdf#p3-4"],
                            payload={
                                "document_ref": "paper_int.pdf",
                                "page_range": "3-4",
                            },
                        ),
                    ],
                    edges=[
                        SeriaEdge(before_id="C1", after_id="C2"),
                        SeriaEdge(before_id="C2", after_id="C3"),
                    ],
                ),
            ],
        ),
        known_methods=KNOWN_METHODS,
    )
    s = res_init.new_state
    frontier = compute_ready_frontier(s)
    assert [f.chunk_id for f in frontier] == ["C1"]

    # Enter C1 -> complete C1 -> unlocks C2 -> activate & complete C2 -> unlocks C3
    for cid, expected_unlocked in (("C1", ["C2"]), ("C2", ["C3"])):
        s = apply_patches(
            s,
            PatchBatchRequest(
                expected_revision=s.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="transition",
                patches=[
                    TransitionStatusPatch(
                        chunk_id=cid, to_status="active", thread_id="thr_calc_1"
                    )
                ],
            ),
        ).new_state
        r_done = apply_patches(
            s,
            PatchBatchRequest(
                expected_revision=s.revision,
                actor="user",
                autonomy_level="user",
                trigger_kind="transition",
                patches=[TransitionStatusPatch(chunk_id=cid, to_status="completed")],
            ),
        )
        assert r_done.newly_ready_chunk_ids == expected_unlocked
        s = r_done.new_state

    # Enter C3 (PDF), read halfway through page 4, then exit Thread with checkpoint
    s = apply_patches(
        s,
        PatchBatchRequest(
            expected_revision=s.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[
                TransitionStatusPatch(
                    chunk_id="C3", to_status="active", thread_id="thr_calc_1"
                )
            ],
        ),
    ).new_state
    cp = Checkpoint(
        thread_id="thr_calc_1",
        step_index=4,
        surface_state_ref="pdf:paper_int.pdf#page=4",
        summary="读到第 4 页引理 2，已高亮换元边界条件",
    )
    s = apply_patches(
        s,
        PatchBatchRequest(
            expected_revision=s.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="thread_exit",
            patches=[
                TransitionStatusPatch(
                    chunk_id="C3", to_status="paused", checkpoint=cp
                )
            ],
        ),
    ).new_state

    assert s.chunks["C3"].status == "paused"
    assert "thread_exited" in s.dirty_flags
    # Wandering launch frontier surfaces paused C3 with its checkpoint summary!
    w_proj = project_for_view(s, "wandering")
    assert w_proj["readyFrontier"][0]["chunk_id"] == "C3"
    assert w_proj["readyFrontier"][0]["has_checkpoint"] is True
    assert "引理 2" in w_proj["readyFrontier"][0]["checkpoint_summary"]

    # Resume C3 -> checkpoint preserved
    s = apply_patches(
        s,
        PatchBatchRequest(
            expected_revision=s.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[
                TransitionStatusPatch(
                    chunk_id="C3", to_status="active", thread_id="thr_calc_2"
                )
            ],
        ),
    ).new_state
    assert s.chunks["C3"].status == "active"
    assert s.chunks["C3"].checkpoint.surface_state_ref == "pdf:paper_int.pdf#page=4"


# =============================================================================
# 6. End-to-End Walkthrough B: Arabic Root `ك-ت-ب` with 2 Real-Time Detours
# =============================================================================


def test_walkthrough_b_arabic_root_with_two_detours_and_horizon_expand():
    s = _empty_state()

    # Init: M1 (root ك-ت-ب, expanded near C1->C2->C3->C4) + far M2 (root د-ر-س)
    s = apply_patches(
        s,
        PatchBatchRequest(
            expected_revision=0,
            actor="global_agent",
            autonomy_level="L3",
            trigger_kind="init",
            reason="按词根构词路径初始化阿拉伯语学习序列",
            patches=[
                CreateTrackPatch(
                    track_id="trk_ar", kind="primary_goal", title="阿拉伯语词根入门"
                ),
                AppendChunksPatch(
                    track_id="trk_ar",
                    chunks=[
                        ChunkDraft(
                            id="M1",
                            chunk_kind="milestone_group",
                            is_composite=True,
                            title="词根 ك-ت-ب 家族",
                            status="queued",
                            horizon_tier="near",
                        ),
                        ChunkDraft(
                            id="M2",
                            chunk_kind="milestone_group",
                            is_composite=True,
                            title="词根 د-ر-س 家族",
                            horizon_tier="far",
                            payload={"target_outcomes": ["掌握学习教育类派生词"]},
                        ),
                    ],
                ),
                AppendChunksPatch(
                    track_id="trk_ar",
                    parent_id="M1",
                    chunks=[
                        _leaf("C1", "词根 ك-ت-ب 与衍生词观察", kind="concept_intro"),
                        _leaf("C2", "脱离中文释义的单词识别", kind="guided_practice"),
                        _leaf("C3", "短句阅读", kind="reading_session"),
                        _leaf("C4", "真实短文独立阅读", kind="mastery_check", payload={"scaffolding_level": "low"}),
                    ],
                    edges=[
                        SeriaEdge(before_id="C1", after_id="C2"),
                        SeriaEdge(before_id="C2", after_id="C3"),
                        SeriaEdge(before_id="C3", after_id="C4"),
                    ],
                ),
            ],
        ),
        known_methods=KNOWN_METHODS,
    ).new_state

    # Complete C1 -> activates C2
    s = apply_patches(
        s,
        PatchBatchRequest(
            expected_revision=s.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[
                TransitionStatusPatch(chunk_id="C1", to_status="active"),
                TransitionStatusPatch(chunk_id="C1", to_status="completed"),
                TransitionStatusPatch(chunk_id="C2", to_status="active"),
            ],
        ),
    ).new_state

    # Real-time Detour #1: confuses كِتاب and كاتِب -> push vowel discrimination D1
    s = apply_patches(
        s,
        PatchBatchRequest(
            expected_revision=s.revision,
            actor="global_agent",
            autonomy_level="L3",
            trigger_kind="detour",
            reason="练习中连续混淆 كِتاب 与 كاتِب，先辨识长短元音",
            evidence_refs=["attempt:ar_01", "attempt:ar_02"],
            patches=[
                PushDetourPatch(
                    target_chunk_id="C2",
                    detour_chunks=[
                        _leaf(
                            "D1",
                            "短元音与长元音辨识",
                            kind="contrastive_drill",
                            presentation_kind="voice_dialogue",
                            payload={
                                "contrast_pairs": [{"a": "كِتاب", "b": "كاتِب"}],
                                "modalities": ["audio_discrimination", "voice_shadowing"],
                            },
                        )
                    ],
                    reason="混淆长短元音",
                    checkpoint=Checkpoint(step_index=2, summary="停在第 3 组单词辨认"),
                )
            ],
        ),
        known_methods=KNOWN_METHODS,
    ).new_state
    assert s.chunks["C2"].status == "detoured"
    assert s.chunks["D1"].status == "active"
    assert detour_stack(s) == ["C2", "D1"]

    # Complete D1 -> automatically rebounds C2 to active!
    r_rebound1 = apply_patches(
        s,
        PatchBatchRequest(
            expected_revision=s.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[TransitionStatusPatch(chunk_id="D1", to_status="completed")],
        ),
    )
    assert r_rebound1.auto_returned_chunk_id == "C2"
    s = r_rebound1.new_state
    assert s.chunks["C2"].status == "active"
    assert s.chunks["C2"].checkpoint.step_index == 2
    assert detour_stack(s) == []

    # Complete C2 -> activate C3 -> Real-time Detour #2 (context discrimination D2) -> complete D2 -> rebound C3
    s = apply_patches(
        s,
        PatchBatchRequest(
            expected_revision=s.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[
                TransitionStatusPatch(chunk_id="C2", to_status="completed"),
                TransitionStatusPatch(chunk_id="C3", to_status="active"),
            ],
        ),
    ).new_state
    s = apply_patches(
        s,
        PatchBatchRequest(
            expected_revision=s.revision,
            actor="global_agent",
            autonomy_level="L3",
            trigger_kind="detour",
            reason="单看词认识，进句子判不出词义，插入语境辨析",
            patches=[
                PushDetourPatch(
                    target_chunk_id="C3",
                    detour_chunks=[
                        _leaf("D2", "语境词义辨析", kind="contrastive_drill")
                    ],
                    reason="语境辨析",
                )
            ],
        ),
        known_methods=KNOWN_METHODS,
    ).new_state
    r_rebound2 = apply_patches(
        s,
        PatchBatchRequest(
            expected_revision=s.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[TransitionStatusPatch(chunk_id="D2", to_status="completed")],
        ),
    )
    assert r_rebound2.auto_returned_chunk_id == "C3"
    s = r_rebound2.new_state

    # Complete C3 & C4, then archive M1
    s = apply_patches(
        s,
        PatchBatchRequest(
            expected_revision=s.revision,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            patches=[
                TransitionStatusPatch(chunk_id="C3", to_status="completed"),
                TransitionStatusPatch(chunk_id="C4", to_status="active"),
                TransitionStatusPatch(chunk_id="C4", to_status="completed"),
                ArchiveMilestonePatch(composite_chunk_id="M1"),
            ],
        ),
    ).new_state
    assert s.chunks["M1"].status == "archived"

    # Canvas projection captures the immutable evolution + both detour links!
    canvas = project_for_view(s, "canvas")
    assert len(canvas["detourLinks"]) == 2
    assert {d["detourChunkId"] for d in canvas["detourLinks"]} == {"D1", "D2"}

    # Rolling Horizon + Offline Precheck now detects M2 needs EXPAND!
    hs = rolling_horizon_status(s)
    assert hs[0].needs_expansion is True
    assert hs[0].unexpanded_milestone_ids == ["M2"]
    pre = evaluate_offline_replan(
        s, now=(s.last_activity_at or datetime.now(UTC)) + timedelta(hours=1)
    )
    assert pre.decision == "EXPAND"
    assert pre.target_track_ids == ["trk_ar"]
