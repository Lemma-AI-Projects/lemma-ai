"""Learner State 的两个只读接口：复习队列与单项 inspector。

三条断言，每一条都是 P1 的产品承诺：

  * **队列只排已掌握且过期的项**，顺序由「过期 × (1+依赖) × 难度」决定 —— 不是按时间。
  * **inspector 把「计入」和「不计入」分开**：用了提示的答对是一条事实，但它不进状态，
    所以它必须出现在 `uncounted` 里，而不是消失。
  * **不在这个空间里的 item 是 404**，和别人的空间一样，不可区分。

只断言客户端看得见的东西；库那一层由 `tests/services/test_knowledge_service.py` 钉住。
Auth 是唯一被伪造的东西，与 `tests/api/test_space_goals_api.py` 同一套做法。
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from core.database import AsyncSessionLocal, engine, get_db
from core.security import CurrentUser, get_current_user
from main import app
from schemas.knowledge import KnowledgeEvidenceIn, KnowledgeImportIn
from services import knowledge_service

KNOWLEDGE = "/api/v1/knowledge"

STRUCTURE = {
    "items": [
        {"ref": "m", "label": "矩阵基础", "kind": "concept"},
        {"ref": "li", "label": "线性无关", "kind": "concept"},
    ],
    "edges": [{"from": "m", "to": "li"}],
}


def run(coro):
    """asyncio.run with the pool drained on both sides (same rule as the other API
    tests: never inside a `with act_as(...)` block)."""

    async def wrapper():
        with contextlib.suppress(Exception):
            await engine.dispose()
        try:
            return await coro
        finally:
            with contextlib.suppress(Exception):
                await engine.dispose()

    return asyncio.run(wrapper())


async def _seed() -> tuple[uuid.UUID, uuid.UUID]:
    user_id, project_id = uuid.uuid4(), uuid.uuid4()
    email = f"kb-{user_id}@example.test"
    async with engine.begin() as conn:
        await conn.execute(
            text("insert into auth.users (id, email) values (:id, :email)"),
            {"id": user_id, "email": email},
        )
        await conn.execute(
            text(
                "insert into profiles (id, email, avatar_color) "
                "values (:id, :email, :color)"
            ),
            {"id": user_id, "email": email, "color": "#000000"},
        )
        await conn.execute(
            text("insert into projects (id, user_id, name) values (:id, :u, :n)"),
            {"id": project_id, "u": user_id, "n": "P1 测试空间"},
        )

    async with AsyncSessionLocal() as db:
        await knowledge_service.import_structure(
            db, project_id=project_id, payload=KnowledgeImportIn(**STRUCTURE)
        )
        items = {row.label: row.id for row in await knowledge_service.list_items(db, project_id=project_id)}
        # 40 天前独立答对：间隔 7 天 → 已过期 33 天（依赖 1 项，分数最高）
        await knowledge_service.record_evidence(
            db,
            project_id=project_id,
            user_id=user_id,
            payload=KnowledgeEvidenceIn(
                project_id=project_id, item_id=items["矩阵基础"], verdict="correct"
            ),
        )
        # 用了提示的答对：写入，但永不计数
        await knowledge_service.record_evidence(
            db,
            project_id=project_id,
            user_id=user_id,
            payload=KnowledgeEvidenceIn(
                project_id=project_id,
                item_id=items["线性无关"],
                verdict="correct",
                hint_used=True,
            ),
        )
    async with engine.begin() as conn:
        # 生产写入路径不许声称一个它没观察到的日期，所以年龄只能在夹具里回填。
        await conn.execute(
            text(
                "update knowledge_evidence set created_at = now() - interval '40 days' "
                "where project_id = :p and user_id = :u"
            ),
            {"p": project_id, "u": user_id},
        )
    return user_id, project_id


async def _drop(*user_ids: uuid.UUID) -> None:
    async with engine.begin() as conn:
        for user_id in user_ids:
            await conn.execute(text("delete from auth.users where id = :id"), {"id": user_id})


@pytest.fixture
def world():
    async def _probe():
        async with engine.connect() as conn:
            await conn.execute(text("select 1"))

    try:
        run(_probe())
    except Exception as exc:  # noqa: BLE001 — any failure means "no database here"
        pytest.skip(f"no database reachable: {type(exc).__name__}: {exc}")

    ids = run(_seed())
    yield ids
    run(_drop(ids[0]))


@pytest.fixture
def act_as():
    def _open(user_id: uuid.UUID) -> TestClient:
        async def _session():
            async with AsyncSessionLocal() as session:
                yield session

        app.dependency_overrides[get_current_user] = lambda: CurrentUser(
            id=user_id, email=None
        )
        app.dependency_overrides[get_db] = _session
        return TestClient(app, raise_server_exceptions=False)

    yield _open
    app.dependency_overrides.clear()


def _item_id(*, project_id: uuid.UUID, label: str) -> uuid.UUID:
    async def _lookup():
        async with AsyncSessionLocal() as db:
            rows = await knowledge_service.list_items(db, project_id=project_id)
            return next(row.id for row in rows if row.label == label)

    return run(_lookup())


def test_review_queue_orders_by_overdue_times_dependents(world, act_as):
    user_id, project_id = world
    client = act_as(user_id)

    body = client.get(f"{KNOWLEDGE}/review/queue", params={"projectId": str(project_id)}).json()

    assert body["dueTotal"] == 1
    assert [item["label"] for item in body["items"]] == ["矩阵基础"]
    only = body["items"][0]
    # 40 天前确认、间隔 7 天 → 过期 33 天；依赖 1 项 → 分数 33 × 2。
    assert round(only["overdueDays"]) == 33
    assert only["dependents"] == 1
    assert only["intervalDays"] == 7
    assert only["score"] == 66.0
    # 没有任何概率字段：设计稿 §0.5 不许出现未校准的数字。
    assert "probability" not in only and "mastery" not in only


def test_inspector_separates_counted_from_uncounted(world, act_as):
    user_id, project_id = world
    client = act_as(user_id)
    item_id = _item_id(project_id=project_id, label="线性无关")

    body = client.get(
        f"{KNOWLEDGE}/items/{item_id}", params={"projectId": str(project_id)}
    ).json()

    # 这条答对用了提示：它是一条记录，但没有移动状态（§05）。
    assert body["value"] == "unassessed"
    assert body["evidenceCount"] == 0
    assert body["evidence"] == []
    assert len(body["uncounted"]) == 1
    assert body["uncounted"][0]["hintUsed"] is True
    assert body["uncounted"][0]["counted"] is False
    # 邻居带自己的值：这是「为什么还没掌握」的答案来源。
    assert [p["label"] for p in body["prerequisites"]] == ["矩阵基础"]
    assert body["review"]["schedulable"] is False
    assert body["review"]["reason"]


def test_an_item_outside_the_space_is_404(world, act_as):
    user_id, project_id = world
    client = act_as(user_id)

    response = client.get(
        f"{KNOWLEDGE}/items/{uuid.uuid4()}", params={"projectId": str(project_id)}
    )

    assert response.status_code == 404
    assert response.json()["detail"] == "item_not_in_space"
