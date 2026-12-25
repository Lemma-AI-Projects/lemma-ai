"""P3 End-to-End PostgreSQL + Offline Sweep + Multi-Track + Grid/Canvas acceptance test.

Verifies all P3 acceptance criteria against real PostgreSQL 17.6:
1. Multi-track openness & V11 cap: create `exploration` + `review` tracks via
   `POST /seria/tracks`; 4th active track is rejected with 422 (`V11_TRACK_LIMIT_EXCEEDED`).
2. Zero-LLM `NO_OP` sweep: pausing a Chunk sets `thread_exited`, yet while
   Near Horizon >= 2 and no LAPSE/WEAK arrived, `seria_offline_replan.run_once()`
   returns `NO_OP`, clears stale dirty flags, bumps ZERO revisions, and makes
   ZERO LLM calls.
3. Rolling Horizon `EXPAND`: completing `C1` drops Near Horizon to 1 (< 2) and
   auto-marks `horizon_low`; after the 5-min grace period, `run_once()` runs
   `EXPAND` on `M2` (creating `C3`, `C4`), leaves `C1` immutably `completed`,
   and does NOT falsely refresh `last_activity_at`.
4. `LAPSE` -> `REPLAN` -> L2 proposal + daily cap (2/day): recording a `correct`
   followed by `incorrect` evidence triggers `REPLAN` via `POST /seria/replan/check`,
   queuing an L2 proposal (not mutating pinned/unstarted items directly); a 3rd
   check on the same day hits `daily_cap_reached` -> `NO_OP` with ZERO LLM calls.
5. Grid & Canvas projections: `GET /seria/projections?mode=grid` and `mode=canvas`
   return all 3 tracks, per-orientation structures, and immutable history nodes.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from ai.seria.types import (
    PlannedEdge,
    PlannedNearChunk,
    SeriaExpandPlan,
    SeriaReplanPlan,
)
from core.database import engine, get_db
from core.security import CurrentUser, get_current_user
from main import app
from seria import CompletionSpec
from tasks import seria_offline_replan

PROJECTS = "/api/v1/projects"


def run(coro):
    async def wrapper():
        with contextlib.suppress(Exception):
            await engine.dispose()
        try:
            return await coro
        finally:
            with contextlib.suppress(Exception):
                await engine.dispose()

    return asyncio.run(wrapper())


async def _create_world() -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    uid, space_id, kp_id = (uuid.uuid4() for _ in range(3))
    email = f"seria-p3-{uid}@example.test"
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
            {"id": uid, "email": email, "color": "#6366F1"},
        )
        await conn.execute(
            text("insert into projects (id, user_id, name) values (:id, :u, :n)"),
            {"id": space_id, "u": uid, "n": "微积分不定积分 P3"},
        )
        await conn.execute(
            text(
                "insert into knowledge_items (id, project_id, label) "
                "values (:id, :p, :l)"
            ),
            {"id": kp_id, "p": space_id, "l": "分部积分选 u 与 dv"},
        )
    return uid, space_id, kp_id


async def _drop_user(uid: uuid.UUID) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("delete from auth.users where id = :id"), {"id": uid})


async def _age_last_activity(space_id: uuid.UUID, minutes_ago: int) -> None:
    past = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    async with engine.begin() as conn:
        await conn.execute(
            text("update seria_spaces set last_activity_at = :ts where space_id = :sid"),
            {"ts": past, "sid": space_id},
        )


async def _insert_evidence(
    space_id: uuid.UUID,
    user_id: uuid.UUID,
    item_id: uuid.UUID,
    verdict: str,
    seconds_ago: int,
) -> None:
    ts = datetime.now(UTC) - timedelta(seconds=seconds_ago)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "insert into knowledge_evidence "
                "(id, project_id, user_id, item_id, verdict, tier, independent, hint_used, created_at) "
                "values (:id, :pid, :uid, :iid, :verdict, 'A', true, false, :ts)"
            ),
            {
                "id": uuid.uuid4(),
                "pid": space_id,
                "uid": user_id,
                "iid": item_id,
                "verdict": verdict,
                "ts": ts,
            },
        )


@pytest.fixture
def world():
    async def _probe():
        async with engine.connect() as conn:
            await conn.execute(text("select 1 from seria_spaces limit 1"))

    try:
        run(_probe())
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"seria tables not reachable: {type(exc).__name__}: {exc}")

    uid, space_id, kp_id = run(_create_world())

    async def _override_user() -> CurrentUser:
        return CurrentUser(id=uid, email=f"seria-p3-{uid}@example.test")

    app.dependency_overrides[get_current_user] = _override_user
    try:
        yield uid, space_id, kp_id
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        app.dependency_overrides.pop(get_db, None)
        run(_drop_user(uid))


def test_p3_multitrack_offline_sweep_and_projections_e2e(world, monkeypatch):
    uid, space_id, kp_id = world

    expand_plan = SeriaExpandPlan(
        milestone_id="M2",
        near_chunks=[
            PlannedNearChunk(
                id="C3",
                parent_milestone_id="M2",
                chunk_kind="concept_intro",
                title="分部积分公式推导",
                objective="从乘积求导逆推分部积分",
                method_hint="direct_explanation",
                kp_refs=[str(kp_id)],
                completion_spec=CompletionSpec(evidence_target="独立写出分部积分公式"),
            ),
            PlannedNearChunk(
                id="C4",
                parent_milestone_id="M2",
                chunk_kind="guided_practice",
                title="反对幂指三选 u 练习",
                objective="准确选择 u 与 dv 完成 2 道例题",
                method_hint="socratic",
                kp_refs=[str(kp_id)],
                completion_spec=CompletionSpec(evidence_target="独立答对 2 道分部积分题"),
            ),
        ],
        edges=[PlannedEdge(before_id="C3", after_id="C4", edge_kind="prerequisite")],
        reason="近端可学单元低于阈值，自动展开阶段二里程碑 M2",
    )

    replan_plan = SeriaReplanPlan(
        summary="针对分部积分回退建议跳过已掌握换元并新增巩固",
        reason="检测到分部积分知识点出现遗忘回退（LAPSE），建议针对性复习",
        target_track_id="trk_review_01",
        new_chunks=[
            PlannedNearChunk(
                id="R1",
                chunk_kind="contrastive_drill",
                title="分部积分选 u 易错对比",
                objective="辨析多项式与对数函数乘积时 u 的选择",
                method_hint="socratic",
                kp_refs=[str(kp_id)],
                completion_spec=CompletionSpec(evidence_target="连续答对 2 题"),
            )
        ],
        skip_chunk_ids=["C2"],
    )

    mock_generate = AsyncMock(side_effect=[expand_plan, replan_plan])
    monkeypatch.setattr("ai.seria.planner.ai_client.generate", mock_generate)

    with TestClient(app) as client:
        # 1. Seed primary track with M1 (near: C1 -> C2) and M2 (far: unexpanded)
        r_seed = client.post(
            f"{PROJECTS}/{space_id}/seria/patches",
            json={
                "expectedRevision": 0,
                "triggerKind": "init",
                "reason": "seed calculus P3",
                "patches": [
                    {
                        "op": "create_track",
                        "track_id": "trk_primary",
                        "kind": "primary_goal",
                        "title": "微积分不定积分",
                        "priority": "high",
                    },
                    {
                        "op": "append_chunks",
                        "track_id": "trk_primary",
                        "chunks": [
                            {
                                "id": "M1",
                                "chunk_kind": "milestone_group",
                                "is_composite": True,
                                "title": "阶段一：基础换元",
                                "status": "queued",
                                "origin": "milestone",
                                "horizon_tier": "near",
                            },
                            {
                                "id": "C1",
                                "chunk_kind": "concept_intro",
                                "title": "原函数与不定积分",
                                "objective": "理解原函数族",
                                "method_hint": "direct_explanation",
                                "horizon_tier": "near",
                                "completion_spec": {"evidence_target": "复述概念"},
                            },
                            {
                                "id": "C2",
                                "chunk_kind": "guided_practice",
                                "title": "第一类换元凑微分",
                                "objective": "掌握凑微分套路",
                                "method_hint": "socratic",
                                "horizon_tier": "near",
                                "completion_spec": {"evidence_target": "做对2题"},
                            },
                            {
                                "id": "M2",
                                "chunk_kind": "milestone_group",
                                "is_composite": True,
                                "title": "阶段二：分部积分",
                                "status": "draft",
                                "origin": "milestone",
                                "horizon_tier": "far",
                            },
                        ],
                        "edges": [
                            {"before_id": "C1", "after_id": "C2", "edge_kind": "prerequisite"}
                        ],
                    },
                ],
            },
        )
        assert r_seed.status_code == 200, r_seed.text

        # 2. Open exploration + review tracks -> 3 active tracks OK; 4th -> 422 V11
        r_exp = client.post(
            f"{PROJECTS}/{space_id}/seria/tracks",
            json={"kind": "exploration", "title": "积分几何直觉探索"},
        )
        assert r_exp.status_code == 200, r_exp.text
        assert len(r_exp.json()["snapshot"]["tracks"]) == 2

        r_rev = client.post(
            f"{PROJECTS}/{space_id}/seria/tracks",
            json={"kind": "review", "title": "高频易错巩固轨"},
        )
        assert r_rev.status_code == 200, r_rev.text
        assert len(r_rev.json()["snapshot"]["tracks"]) == 3

        r_fourth = client.post(
            f"{PROJECTS}/{space_id}/seria/tracks",
            json={"kind": "exploration", "title": "第四条超限轨"},
        )
        assert r_fourth.status_code == 422
        assert "V11_TRACK_LIMIT" in r_fourth.text

        rev_after_tracks = r_rev.json()["revision"]

        # 3. Activate + pause C1 (creates `thread_exited` dirty flag while near_remaining=2)
        r_act = client.post(
            f"{PROJECTS}/{space_id}/seria/chunks/C1/activate",
            json={"expectedRevision": rev_after_tracks},
        )
        assert r_act.status_code == 200
        r_pause = client.post(
            f"{PROJECTS}/{space_id}/seria/chunks/C1/checkpoint",
            json={
                "expectedRevision": r_act.json()["revision"],
                "checkpoint": {"step_index": 1, "summary": "暂停在例题1"},
                "pause": True,
            },
        )
        assert r_pause.status_code == 200
        rev_before_noop = r_pause.json()["revision"]
        assert "thread_exited" in r_pause.json()["snapshot"]["dirtyFlags"]

        # Age last_activity_at past 5 min -> offline sweep must decide NO_OP (0 LLM calls!)
        run(_age_last_activity(space_id, minutes_ago=12))
        sweep_noop = run(seria_offline_replan.run_once(batch_size=50))
        assert sweep_noop.no_op >= 1
        assert mock_generate.await_count == 0

        snap_after_noop = client.get(f"{PROJECTS}/{space_id}/seria").json()
        assert snap_after_noop["revision"] == rev_before_noop
        assert snap_after_noop["dirtyFlags"] == []

        # 4. Resume & complete C1 -> near remaining drops to 1 (<2) -> auto `horizon_low`
        r_resume = client.post(
            f"{PROJECTS}/{space_id}/seria/chunks/C1/activate",
            json={"expectedRevision": snap_after_noop["revision"]},
        )
        assert r_resume.status_code == 200
        r_complete = client.post(
            f"{PROJECTS}/{space_id}/seria/patches",
            json={
                "expectedRevision": r_resume.json()["revision"],
                "triggerKind": "transition",
                "reason": "complete C1",
                "patches": [
                    {"op": "transition_status", "chunk_id": "C1", "to_status": "completed"}
                ],
            },
        )
        assert r_complete.status_code == 200
        assert "horizon_low" in r_complete.json()["snapshot"]["dirtyFlags"]

        run(_age_last_activity(space_id, minutes_ago=15))
        activity_before_expand = client.get(f"{PROJECTS}/{space_id}/seria").json()[
            "lastActivityAt"
        ]
        sweep_expand = run(seria_offline_replan.run_once(batch_size=50))
        assert sweep_expand.expanded >= 1
        assert mock_generate.await_count == 1

        snap_after_expand = client.get(f"{PROJECTS}/{space_id}/seria").json()
        chunk_map = {c["id"]: c for c in snap_after_expand["chunks"]}
        assert "C3" in chunk_map and "C4" in chunk_map
        assert chunk_map["C1"]["status"] == "completed"  # immutable history
        assert snap_after_expand["dirtyFlags"] == []
        assert snap_after_expand["lastActivityAt"] == activity_before_expand

        # 5. Inject LAPSE evidence (correct -> incorrect) -> REPLAN queues L2 proposal (count=2/2)
        run(_insert_evidence(space_id, uid, kp_id, "correct", seconds_ago=600))
        run(_insert_evidence(space_id, uid, kp_id, "incorrect", seconds_ago=60))

        # Dry-run first: zero LLM calls, predicts REPLAN
        r_dry = client.post(
            f"{PROJECTS}/{space_id}/seria/replan/check",
            json={"dryRun": True, "ignoreGrace": True},
        )
        assert r_dry.status_code == 200
        assert r_dry.json()["decision"] == "REPLAN"
        assert r_dry.json()["llmCalled"] is False
        assert mock_generate.await_count == 1

        # Real execution: calls replan planner (2nd LLM call) and escalates to L2 proposal
        r_replan = client.post(
            f"{PROJECTS}/{space_id}/seria/replan/check",
            json={"dryRun": False, "ignoreGrace": True},
        )
        assert r_replan.status_code == 200, r_replan.text
        replan_body = r_replan.json()
        assert replan_body["decision"] == "REPLAN"
        assert replan_body["llmCalled"] is True
        assert replan_body["escalatedToProposal"] is True
        assert replan_body["proposal"] is not None
        assert mock_generate.await_count == 2

        # 6. 3rd offline replan check same day -> daily_cap_reached -> NO_OP (0 extra LLM calls!)
        r_capped = client.post(
            f"{PROJECTS}/{space_id}/seria/replan/check",
            json={"dryRun": False, "ignoreGrace": True},
        )
        assert r_capped.status_code == 200
        assert r_capped.json()["decision"] == "NO_OP"
        assert r_capped.json()["reason"] == "daily_cap_reached"
        assert r_capped.json()["llmCalled"] is False
        assert mock_generate.await_count == 2

        # 7. Verify Grid & Canvas projections
        r_grid = client.get(
            f"{PROJECTS}/{space_id}/seria/projections", params={"mode": "grid"}
        )
        assert r_grid.status_code == 200
        grid = r_grid.json()
        assert len(grid["tracks"]) == 3
        assert grid["pendingProposalsCount"] == 1
        assert len(grid["orientations"]["goal"]["trackIds"]) == 1
        assert len(grid["orientations"]["exploration"]["trackIds"]) == 1
        assert len(grid["orientations"]["reflection"]["trackIds"]) == 1

        r_canvas = client.get(
            f"{PROJECTS}/{space_id}/seria/projections", params={"mode": "canvas"}
        )
        assert r_canvas.status_code == 200
        canvas = r_canvas.json()
        assert len(canvas["tracks"]) == 3
        assert any(
            n["id"] == "C1" and n["status"] == "completed" and n["trackKind"] == "primary_goal"
            for n in canvas["nodes"]
        )
