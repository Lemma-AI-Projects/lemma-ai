"""P1 End-to-End PostgreSQL + FastAPI + AgentContext acceptance test.

Verifies the exact P1 acceptance criterion from `02-seria-execution-plan.md` §8:
  用户新建 Space -> 空白 Meta Chunk 初始化 -> Onboarding 升级为真实序列 ->
  连续学完 2 个 Chunk -> 中途保存断点关闭页面 -> 再次进入恢复画布与对话线程 ->
  Global Agent 上下文 (`agent_context_service.assemble`) 精准拿到当前 Chunk
  与断点信息（零上下文丢失）-> Rolling Horizon 懒展开 M2。
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from ai.seria import (
    PlannedEdge,
    PlannedMilestone,
    PlannedNearChunk,
    SeriaExpandPlan,
    SeriaInitPlan,
)
from core.database import AsyncSessionLocal, engine, get_db
from core.security import CurrentUser, get_current_user
from main import app
from seria import CompletionSpec
from services import agent_context_service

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


async def _create_user() -> uuid.UUID:
    uid = uuid.uuid4()
    email = f"seria-p1-{uid}@example.test"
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
    return uid


async def _drop_user(uid: uuid.UUID) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("delete from auth.users where id = :id"), {"id": uid})


@pytest.fixture
def user_id():
    async def _probe():
        async with engine.connect() as conn:
            await conn.execute(text("select 1 from seria_spaces limit 1"))

    try:
        run(_probe())
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"seria tables not reachable: {type(exc).__name__}: {exc}")

    uid = run(_create_user())
    yield uid
    run(_drop_user(uid))


@pytest.fixture
def act_as():
    def _open(uid: uuid.UUID) -> TestClient:
        async def _session():
            async with AsyncSessionLocal() as session:
                yield session

        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            id=uid, email=None
        )
        app.dependency_overrides[get_db] = _session
        return TestClient(app, raise_server_exceptions=False)

    yield _open
    app.dependency_overrides.clear()


def _spec(target: str) -> CompletionSpec:
    return CompletionSpec(rule="evidence_threshold", evidence_target=target)


def test_p1_acceptance_new_space_complete_two_chunks_pause_resume_and_expand(
    user_id, act_as, monkeypatch
):
    init_plan = SeriaInitPlan(
        track_title="不定积分冲刺",
        track_priority="high",
        milestones=[
            PlannedMilestone(id="M1", title="换元与分部积分"),
            PlannedMilestone(id="M2", title="有理函数积分专题"),
        ],
        near_chunks=[
            PlannedNearChunk(
                id="C1",
                parent_milestone_id="M1",
                chunk_kind="concept_intro",
                title="第一类换元法",
                objective="识别凑微分结构",
                method_hint="direct_explanation",
                completion_spec=_spec("说出 2 个凑微分例子"),
            ),
            PlannedNearChunk(
                id="C2",
                parent_milestone_id="M1",
                chunk_kind="guided_practice",
                title="分部积分法练习",
                objective="用 LIATE 法则选 u 和 dv",
                method_hint="socratic",
                completion_spec=_spec("完成 2 道分部积分"),
            ),
            PlannedNearChunk(
                id="C3",
                parent_milestone_id="M1",
                chunk_kind="reading_session",
                title="三角换元讲义精读",
                objective="掌握 sin/tan/sec 三种换元对应根式",
                method_hint="direct_explanation",
                presentation_kind="pdf_reader",
                completion_spec=_spec("读完讲义并总结 3 种模板"),
            ),
        ],
        edges=[
            PlannedEdge(before_id="C1", after_id="C2"),
            PlannedEdge(before_id="C2", after_id="C3"),
        ],
        reason="按由浅入深排列三个近端单元，M2 留到后续惰性展开",
    )
    expand_plan = SeriaExpandPlan(
        milestone_id="M2",
        near_chunks=[
            PlannedNearChunk(
                id="M2_C1",
                parent_milestone_id="M2",
                chunk_kind="concept_intro",
                title="部分分式拆解规则",
                objective="拆分一次与二次不可约因子",
                method_hint="direct_explanation",
                completion_spec=_spec("拆解 2 道例题"),
            ),
            PlannedNearChunk(
                id="M2_C2",
                parent_milestone_id="M2",
                chunk_kind="mastery_check",
                title="有理函数综合自测",
                objective="独立完成 3 题综合积分",
                method_hint="socratic",
                completion_spec=_spec("3 题全部正确"),
                payload={"scaffolding_level": "low"},
            ),
        ],
        edges=[PlannedEdge(before_id="M2_C1", after_id="M2_C2")],
        reason="M1 已推进至尾声，展开 M2",
    )

    page_id_str = str(uuid.uuid4())
    thread_id = "thr_calc_resume_01"

    with act_as(user_id) as client:
        # 1. Create Space -> automatically initialized via Path 1 (blank Meta Chunk, rev 1)
        r_proj = client.post(PROJECTS, json={"name": "微积分不定积分"})
        assert r_proj.status_code == 201, r_proj.text
        space_id = r_proj.json()["id"]

        r_seria0 = client.get(f"{PROJECTS}/{space_id}/seria")
        assert r_seria0.status_code == 200
        s0 = r_seria0.json()
        assert s0["revision"] == 1
        assert len(s0["chunks"]) == 1
        assert s0["chunks"][0]["chunk_kind"] == "meta_empty"

        # Blank init again is idempotent (no error, rev stays 1)
        r_blank_again = client.post(
            f"{PROJECTS}/{space_id}/seria/init", json={"mode": "blank"}
        )
        assert r_blank_again.status_code == 200
        assert r_blank_again.json()["applied"] is False
        assert r_blank_again.json()["revision"] == 1

        # 2. Upgrade from Meta Chunk via Path 3 (`onboarding` -> calls mocked seria_init)
        monkeypatch.setattr(
            "ai.seria.planner.ai_client.generate", AsyncMock(return_value=init_plan)
        )
        r_init = client.post(
            f"{PROJECTS}/{space_id}/seria/init",
            json={
                "mode": "onboarding",
                "goalSummary": "一个月内微积分期末考到 95 分以上",
                "startingPoint": "学过求导，不定积分还不熟",
            },
        )
        assert r_init.status_code == 200, r_init.text
        d_init = r_init.json()
        assert d_init["applied"] is True
        assert d_init["revision"] == 2
        chunks_map = {c["id"]: c for c in d_init["snapshot"]["chunks"]}
        assert chunks_map["chk_meta_01"]["status"] == "skipped"
        assert chunks_map["C1"]["status"] == "ready"
        assert chunks_map["C2"]["status"] == "queued"

        # 3. Complete C1 (rev 2 -> 3) and C2 (rev 3 -> 4) -> unlocks C3
        r_c1 = client.post(
            f"{PROJECTS}/{space_id}/seria/patches",
            json={
                "expectedRevision": 2,
                "triggerKind": "transition",
                "patches": [
                    {"op": "transition_status", "chunk_id": "C1", "to_status": "active"},
                    {"op": "transition_status", "chunk_id": "C1", "to_status": "completed"},
                ],
            },
        )
        assert r_c1.status_code == 200
        assert r_c1.json()["newlyReadyChunkIds"] == ["C2"]

        r_c2 = client.post(
            f"{PROJECTS}/{space_id}/seria/patches",
            json={
                "expectedRevision": 3,
                "triggerKind": "transition",
                "patches": [
                    {"op": "transition_status", "chunk_id": "C2", "to_status": "active"},
                    {"op": "transition_status", "chunk_id": "C2", "to_status": "completed"},
                ],
            },
        )
        assert r_c2.status_code == 200
        assert r_c2.json()["newlyReadyChunkIds"] == ["C3"]

        # 4. Activate C3, save mid-read checkpoint & pause (simulates leaving page)
        r_act = client.post(
            f"{PROJECTS}/{space_id}/seria/chunks/C3/activate",
            json={"expectedRevision": 4, "threadId": thread_id},
        )
        assert r_act.status_code == 200
        assert r_act.json()["revision"] == 5

        r_cp = client.post(
            f"{PROJECTS}/{space_id}/seria/chunks/C3/checkpoint",
            json={
                "expectedRevision": 5,
                "pause": True,
                "checkpoint": {
                    "thread_id": thread_id,
                    "step_index": 2,
                    "surface_state_ref": f"page:{page_id_str}",
                    "summary": "读到三角换元 tan 模板例题 2",
                },
            },
        )
        assert r_cp.status_code == 200
        assert r_cp.json()["revision"] == 6

        # 5. Return to page: GET /seria shows C3 paused with exact checkpoint -> resume!
        r_back = client.get(f"{PROJECTS}/{space_id}/seria")
        assert r_back.status_code == 200
        back_c3 = {c["id"]: c for c in r_back.json()["chunks"]}["C3"]
        assert back_c3["status"] == "paused"
        assert back_c3["checkpoint"]["thread_id"] == thread_id
        assert back_c3["checkpoint"]["surface_state_ref"] == f"page:{page_id_str}"

        r_resume = client.post(
            f"{PROJECTS}/{space_id}/seria/chunks/C3/activate",
            json={"expectedRevision": 6, "threadId": thread_id},
        )
        assert r_resume.status_code == 200
        assert r_resume.json()["revision"] == 7

        # 6. Rolling Horizon lazy expand M2 (only 1 near chunk C3 left -> needs_expansion=True)
        assert r_resume.json()["snapshot"]["horizonStatus"][0]["needs_expansion"] is True
        monkeypatch.setattr(
            "ai.seria.planner.ai_client.generate", AsyncMock(return_value=expand_plan)
        )
        r_exp = client.post(f"{PROJECTS}/{space_id}/seria/expand", json={})
        assert r_exp.status_code == 200, r_exp.text
        assert r_exp.json()["revision"] == 8
        exp_chunks = {c["id"]: c for c in r_exp.json()["snapshot"]["chunks"]}
        assert exp_chunks["M2_C1"]["status"] == "ready"
        assert exp_chunks["M2_C2"]["status"] == "queued"

    # 7. Verify Global Agent Context (`agent_context_service.build_agent_context`) injects
    #    the resumed Chunk AND exact checkpoint with zero context loss!
    async def _check_agent_context():
        async with AsyncSessionLocal() as db:
            ctx = await agent_context_service.build_agent_context(
                db, user_id=user_id, project_id=uuid.UUID(space_id)
            )
            assert ctx is not None
            assert "三角换元讲义精读" in ctx.prompt_block
            assert "读到三角换元 tan 模板例题 2" in ctx.prompt_block
            assert f"page:{page_id_str}" in ctx.prompt_block
            dig = ctx.digest()
            assert dig["seria"]["initialized"] is True
            assert dig["seria"]["activeChunk"]["id"] == "C3"
            assert dig["seria"]["activeChunk"]["hasCheckpoint"] is True

    run(_check_agent_context())


def test_p1_conversation_init_path_and_reinit_guard(user_id, act_as, monkeypatch):
    plan = SeriaInitPlan(
        track_title="阿拉伯语词根",
        track_priority="high",
        milestones=[PlannedMilestone(id="M1", title="词根 ك-ت-ب 家族")],
        near_chunks=[
            PlannedNearChunk(
                id="C1",
                parent_milestone_id="M1",
                chunk_kind="concept_intro",
                title="词根 ك-ت-ب 观察",
                objective="识别词根与派生词联系",
                method_hint="direct_explanation",
                completion_spec=_spec("认出 3 个派生词"),
            ),
            PlannedNearChunk(
                id="C2",
                parent_milestone_id="M1",
                chunk_kind="guided_practice",
                title="脱离中文释义辨认",
                objective="直接看词识义",
                method_hint="socratic",
                completion_spec=_spec("正确辨认 4 个词"),
            ),
        ],
        edges=[PlannedEdge(before_id="C1", after_id="C2")],
        reason="从词根构词规律切入而非死背单词表",
    )
    monkeypatch.setattr(
        "ai.seria.planner.ai_client.generate", AsyncMock(return_value=plan)
    )

    with act_as(user_id) as client:
        space_id = client.post(PROJECTS, json={"name": "阿拉伯语空间"}).json()["id"]
        r_conv = client.post(
            f"{PROJECTS}/{space_id}/seria/init",
            json={
                "mode": "conversation",
                "goalSummary": "学会阿拉伯语基础词根构词法",
                "planNotes": "不要死背单词表，先从书写词根入手",
            },
        )
        assert r_conv.status_code == 200, r_conv.text
        assert r_conv.json()["revision"] == 2

        # Re-initializing an already-active non-meta Seria must be refused (422)
        r_again = client.post(
            f"{PROJECTS}/{space_id}/seria/init",
            json={"mode": "conversation", "goalSummary": "推翻重来"},
        )
        assert r_again.status_code == 422
        assert r_again.json()["detail"]["code"] == "seria_validation_failed"
