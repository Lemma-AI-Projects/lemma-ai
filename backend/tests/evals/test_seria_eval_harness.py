"""P4 Offline Evaluation Harness unit, AST boundary, CLI & real-Postgres audit tests."""

from __future__ import annotations

import ast
import asyncio
import contextlib
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import text

from evals.seria import (
    EvalReport,
    EvidenceOutcomeSample,
    MetricSummary,
    PlannerAttemptTrace,
    PrecheckTrace,
    RatioStat,
    compare_reports,
    compute_ledger_metrics,
    evaluate_thresholds,
    render_comparison_markdown,
    render_markdown_report,
    replay_revisions,
)
from evals.seria.db_loader import dump_snapshot, load_snapshot, load_space_snapshot_from_db
from evals.seria.runner import EvalRunConfig, audit_snapshot, run_benchmark
from seria import (
    AppendChunksPatch,
    Checkpoint,
    ChunkDraft,
    CompletionSpec,
    CreateTrackPatch,
    PatchBatchRequest,
    ProposalDraft,
    PushDetourPatch,
    RevisionRecord,
    SeriaEdge,
    TransitionStatusPatch,
    commit_patches,
    create_proposal,
    resolve_proposal,
    undo_revision,
)


def _run(coro):
    from core.database import engine

    async def wrapper():
        with contextlib.suppress(Exception):
            await engine.dispose()
        try:
            return await coro
        finally:
            with contextlib.suppress(Exception):
                await engine.dispose()

    return asyncio.run(wrapper())


def test_pure_eval_modules_have_zero_llm_or_sqlalchemy_imports():
    """Offline evaluation core must stay portable (no LLM SDKs, no SQLAlchemy)."""
    eval_dir = Path(__file__).resolve().parents[2] / "evals" / "seria"
    forbidden = ("ai", "sqlalchemy", "asyncpg", "openai", "anthropic", "pydantic_ai")
    for filename in ("types.py", "metrics.py", "replay.py", "compare.py", "__init__.py"):
        tree = ast.parse((eval_dir / filename).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in forbidden, f"{filename} imports forbidden {alias.name}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                assert top not in forbidden, f"{filename} imports from forbidden {node.module}"


def test_metrics_zero_sample_returns_none_and_exact_ratios():
    # Empty ledger -> all ratios must be None (honest no_sample, never fake 0%/100%)
    empty = compute_ledger_metrics(revisions=[], proposals=[])
    assert empty.first_pass_validation.rate is None
    assert empty.plan_churn.rate is None
    assert empty.detour_resolution.rate is None
    assert empty.proposal_acceptance.rate is None
    assert empty.l3_undo.rate is None
    assert empty.offline_noop_savings.rate is None
    assert empty.checkpoint_resume.rate is None
    thresholds = evaluate_thresholds(empty)
    assert all(t.status == "no_sample" for t in thresholds)

    # Planner + precheck traces compute exact M1 & M5 with V-rule histogram
    traces = [
        PlannerAttemptTrace(
            scenario="s1",
            use_case="seria_init",
            attempt_count=1,
            first_pass_valid=True,
            final_valid=True,
        ),
        PlannerAttemptTrace(
            scenario="s1",
            use_case="seria_detour",
            attempt_count=2,
            first_pass_valid=False,
            final_valid=True,
            violated_rules=["V08_NEAR_CONTRACT"],
        ),
    ]
    prechecks = [
        PrecheckTrace(
            scenario="s1", step_label="p1", decision="NO_OP", reason="clean", llm_called=False
        ),
        PrecheckTrace(
            scenario="s1", step_label="p2", decision="NO_OP", reason="clean", llm_called=False
        ),
        PrecheckTrace(
            scenario="s1", step_label="p3", decision="EXPAND", reason="low", llm_called=True
        ),
    ]
    m = compute_ledger_metrics(
        revisions=[],
        proposals=[],
        planner_traces=traces,
        precheck_traces=prechecks,
    )
    assert m.first_pass_validation.rate == 0.5
    assert m.rule_violation_counts == {"V08_NEAR_CONTRACT": 1}
    assert m.offline_noop_savings.numerator == 2
    assert m.offline_noop_savings.denominator == 3


def test_replay_catches_revision_gaps_and_illegal_terminal_mutation():
    sid, uid = uuid.uuid4(), uuid.uuid4()
    now = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)
    revs = [
        RevisionRecord(
            space_id=sid,
            revision=1,
            actor="user",
            autonomy_level="user",
            trigger_kind="init",
            reason="init",
            patches=[
                {"op": "create_track", "track_id": "T1", "kind": "primary_goal", "title": "T1"},
                {
                    "op": "append_chunks",
                    "track_id": "T1",
                    "chunks": [
                        {
                            "id": "C1",
                            "chunk_kind": "concept_intro",
                            "title": "C1",
                            "objective": "obj",
                            "method_hint": "socratic",
                            "completion_spec": {"evidence_target": "done"},
                        }
                    ],
                },
            ],
            created_at=now,
        ),
        # Deliberate gap: jumps from rev 1 -> rev 3
        RevisionRecord(
            space_id=sid,
            revision=3,
            actor="user",
            autonomy_level="user",
            trigger_kind="transition",
            reason="gap",
            patches=[{"op": "transition_status", "chunk_id": "C1", "to_status": "active"}],
            created_at=now + timedelta(minutes=1),
        ),
    ]
    _, ver = replay_revisions(sid, uid, revs, known_methods=["socratic"])
    assert ver.ok is False
    assert ver.contiguous is False
    assert any("revision gap" in e for e in ver.errors)


@pytest.mark.asyncio
async def test_golden_deterministic_benchmark_and_ab_comparison(tmp_path: Path):
    report = await run_benchmark(EvalRunConfig(mode="deterministic", label="baseline-v1"))
    assert len(report.scenarios) == 6
    assert all(s.passed and s.replay_ok for s in report.scenarios), [
        (s.name, s.failures) for s in report.scenarios if not s.passed
    ]
    assert report.all_passed, [
        (t.metric, t.formatted, t.status) for t in report.thresholds if t.status == "fail"
    ]

    # Idle week scenario hard-asserts 100% NO_OP savings
    idle = next(s for s in report.scenarios if s.name == "idle_zero_waste_week")
    assert idle.metrics.offline_noop_savings.rate == 1.0

    md = render_markdown_report(report)
    assert "M1 校验一次通过率" in md
    assert "M5 离线 NO_OP 省钱率" in md

    # Compare against a degraded candidate -> must flag regressions
    degraded_metrics = report.metrics.model_copy(
        update={
            "first_pass_validation": RatioStat(numerator=3, denominator=5),
            "l3_undo": RatioStat(numerator=2, denominator=5),
        }
    )
    candidate = EvalReport(
        label="candidate-regressed",
        mode="deterministic",
        metrics=degraded_metrics,
        thresholds=evaluate_thresholds(degraded_metrics),
    )
    comp = compare_reports(report, candidate, tolerance=0.02)
    assert comp.passed is False
    assert len(comp.regressions) >= 2
    assert len(comp.threshold_failures) >= 2
    comp_md = render_comparison_markdown(comp)
    assert "REGRESSED" in comp_md

    # JSON round-trip via CLI compare subcommand
    base_file = tmp_path / "base.json"
    cand_file = tmp_path / "cand.json"
    base_file.write_text(report.model_dump_json(), encoding="utf-8")
    cand_file.write_text(candidate.model_dump_json(), encoding="utf-8")

    from scripts import seria_eval

    assert seria_eval.main(["compare", str(base_file), str(cand_file)]) == 0
    assert (
        seria_eval.main(
            ["compare", str(base_file), str(cand_file), "--fail-on-regression"]
        )
        == 1
    )


def test_real_postgres_readonly_audit_and_snapshot_reproducibility(tmp_path: Path):
    """Real Postgres E2E: build a lifecycle, audit read-only, dump & reload snapshot byte-identically."""
    from core.database import AsyncSessionLocal, engine

    async def _probe():
        async with engine.connect() as conn:
            await conn.execute(text("select 1 from seria_spaces limit 1"))

    try:
        _run(_probe())
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"seria tables not reachable: {type(exc).__name__}: {exc}")

    uid, space_id = uuid.uuid4(), uuid.uuid4()
    email = f"seria-p4-{uid}@example.test"

    async def _scenario_and_audit():
        async with engine.begin() as conn:
            await conn.execute(
                text("insert into auth.users (id, email) values (:id, :email)"),
                {"id": uid, "email": email},
            )
            await conn.execute(
                text(
                    "insert into profiles (id, email, avatar_color) "
                    "values (:id, :email, :color)"
                ),
                {"id": uid, "email": email, "color": "#8B5CF6"},
            )
            await conn.execute(
                text("insert into projects (id, user_id, name) values (:id, :u, :n)"),
                {"id": space_id, "u": uid, "n": "P4 真实回放审计空间"},
            )

        methods = ["direct_explanation", "socratic"]
        async with AsyncSessionLocal() as db:
            # rev 1: init
            r1, _ = await commit_patches(
                db,
                space_id=space_id,
                user_id=uid,
                request=PatchBatchRequest(
                    expected_revision=0,
                    actor="global_agent",
                    autonomy_level="L3",
                    trigger_kind="init",
                    reason="P4 init",
                    patches=[
                        CreateTrackPatch(
                            track_id="T1", kind="primary_goal", title="主线"
                        ),
                        AppendChunksPatch(
                            track_id="T1",
                            chunks=[
                                ChunkDraft(
                                    id="C1",
                                    chunk_kind="concept_intro",
                                    title="概念一",
                                    objective="理解概念一",
                                    method_hint="direct_explanation",
                                    completion_spec=CompletionSpec(evidence_target="复述"),
                                ),
                                ChunkDraft(
                                    id="C2",
                                    chunk_kind="guided_practice",
                                    title="练习二",
                                    objective="完成练习二",
                                    method_hint="socratic",
                                    completion_spec=CompletionSpec(evidence_target="答对2题"),
                                ),
                            ],
                            edges=[SeriaEdge(before_id="C1", after_id="C2")],
                        ),
                    ],
                ),
                known_methods=methods,
            )
            # rev 2: activate -> rev 3: pause with checkpoint -> rev 4: resume + complete C1
            r2, _ = await commit_patches(
                db,
                space_id=space_id,
                user_id=uid,
                request=PatchBatchRequest(
                    expected_revision=r1.new_state.revision,
                    actor="user",
                    autonomy_level="user",
                    trigger_kind="transition",
                    patches=[TransitionStatusPatch(chunk_id="C1", to_status="active")],
                ),
                known_methods=methods,
            )
            r3, _ = await commit_patches(
                db,
                space_id=space_id,
                user_id=uid,
                request=PatchBatchRequest(
                    expected_revision=r2.new_state.revision,
                    actor="user",
                    autonomy_level="user",
                    trigger_kind="thread_exit",
                    patches=[
                        TransitionStatusPatch(
                            chunk_id="C1",
                            to_status="paused",
                            checkpoint=Checkpoint(step_index=1, summary="停在例题1"),
                        )
                    ],
                ),
                known_methods=methods,
            )
            r4, _ = await commit_patches(
                db,
                space_id=space_id,
                user_id=uid,
                request=PatchBatchRequest(
                    expected_revision=r3.new_state.revision,
                    actor="user",
                    autonomy_level="user",
                    trigger_kind="transition",
                    patches=[
                        TransitionStatusPatch(chunk_id="C1", to_status="active"),
                        TransitionStatusPatch(chunk_id="C1", to_status="completed"),
                        TransitionStatusPatch(chunk_id="C2", to_status="active"),
                    ],
                ),
                known_methods=methods,
            )
            # rev 5: push L3 detour -> rev 6: complete detour (rebound C2) -> rev 7: complete C2
            r5, _ = await commit_patches(
                db,
                space_id=space_id,
                user_id=uid,
                request=PatchBatchRequest(
                    expected_revision=r4.new_state.revision,
                    actor="global_agent",
                    autonomy_level="L3",
                    trigger_kind="detour",
                    reason="补救先修概念",
                    patches=[
                        PushDetourPatch(
                            target_chunk_id="C2",
                            detour_chunks=[
                                ChunkDraft(
                                    id="D1",
                                    chunk_kind="contrastive_drill",
                                    title="补救辨析",
                                    objective="解决混淆",
                                    origin="remedial_detour",
                                    method_hint="socratic",
                                    completion_spec=CompletionSpec(evidence_target="做对2题"),
                                )
                            ],
                            reason="补救先修概念",
                        )
                    ],
                ),
                known_methods=methods,
            )
            r6, _ = await commit_patches(
                db,
                space_id=space_id,
                user_id=uid,
                request=PatchBatchRequest(
                    expected_revision=r5.new_state.revision,
                    actor="user",
                    autonomy_level="user",
                    trigger_kind="transition",
                    patches=[TransitionStatusPatch(chunk_id="D1", to_status="completed")],
                ),
                known_methods=methods,
            )
            r7, _ = await commit_patches(
                db,
                space_id=space_id,
                user_id=uid,
                request=PatchBatchRequest(
                    expected_revision=r6.new_state.revision,
                    actor="user",
                    autonomy_level="user",
                    trigger_kind="transition",
                    patches=[TransitionStatusPatch(chunk_id="C2", to_status="completed")],
                ),
                known_methods=methods,
            )
            # Create + reject 1 L2 proposal to populate M4a
            prop, _ = await create_proposal(
                db,
                space_id=space_id,
                user_id=uid,
                draft=ProposalDraft(
                    base_revision=r7.new_state.revision,
                    actor="global_agent",
                    summary="建议额外加练",
                    reason="测试提案",
                    patches=[],
                ),
            )
            await resolve_proposal(
                db,
                space_id=space_id,
                user_id=uid,
                proposal_id=prop.id,
                decision="reject",
                note="不需要",
                known_methods=methods,
            )

            # Read-only DB audit
            snap = await load_space_snapshot_from_db(db, space_id=space_id, user_id=uid)
            return snap

    try:
        snap = _run(_scenario_and_audit())
        report_db = audit_snapshot(snap, known_methods=["direct_explanation", "socratic"])
        assert report_db.replay is not None and report_db.replay.ok is True
        assert report_db.replay.replayed_count == 7
        assert report_db.metrics.detour_resolution.rate == 1.0  # D1 -> C2 completed
        assert report_db.metrics.checkpoint_resume.rate == 1.0  # C1 paused -> resumed -> completed
        assert report_db.metrics.l3_undo.rate == 0.0  # 0/1 undone
        assert report_db.metrics.proposal_acceptance.numerator == 0
        assert report_db.metrics.proposal_acceptance.denominator == 1

        # Snapshot dump & reload reproduces metrics byte-identically offline
        snap_path = tmp_path / "space_audit.json"
        dump_snapshot(snap, snap_path)
        reloaded = load_snapshot(snap_path)
        report_offline = audit_snapshot(
            reloaded, known_methods=["direct_explanation", "socratic"]
        )
        assert report_offline.metrics == report_db.metrics
        assert report_offline.replay == report_db.replay
    finally:
        async def _cleanup():
            async with engine.begin() as conn:
                await conn.execute(
                    text("delete from auth.users where id = :id"), {"id": uid}
                )

        _run(_cleanup())
