"""审计适配层：把库里的行喂给纯核心时，不能丢掉推导会读的东西。

这个文件存在的原因是一次真实事故：`to_records` 最初只搬了 `response_ref`，
没搬特征行，于是审计自己重算出来的 `duplicate_attempts` 是 0，而
`compute_state` 算出来是 1。**一个假的「0 条重复」比没有这个数字更糟** ——
它会让 P0 的重复率看起来合格。

两条断言对应两件事：特征行到达 `AuditRecord`；审计报的折叠数与生产推导一致。
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid

import pytest
from sqlalchemy import text

from ai.knowledge_audit import AuditRecord
from core.database import AsyncSessionLocal, engine
from schemas.knowledge import KnowledgeEvidenceIn, KnowledgeImportIn
from services import knowledge_audit_service, knowledge_service

STRUCTURE = {"items": [{"ref": "m", "label": "矩阵基础", "kind": "concept"}], "edges": []}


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


@pytest.fixture
def seeded():
    async def _probe():
        async with engine.connect() as conn:
            await conn.execute(text("select 1"))

    try:
        run(_probe())
    except Exception as exc:  # noqa: BLE001 — any failure means "no database here"
        pytest.skip(f"no database reachable: {type(exc).__name__}: {exc}")

    user_id, project_id = uuid.uuid4(), uuid.uuid4()
    email = f"audit-{user_id}@example.test"

    async def _seed():
        async with engine.begin() as conn:
            await conn.execute(
                text("insert into auth.users (id, email) values (:id, :email)"),
                {"id": user_id, "email": email},
            )
            await conn.execute(
                text(
                    "insert into profiles (id, email, avatar_color) "
                    "values (:id, :email, 'x')"
                ),
                {"id": user_id, "email": email},
            )
            await conn.execute(
                text("insert into projects (id, user_id, name) values (:id, :u, 'audit')"),
                {"id": project_id, "u": user_id},
            )
        async with AsyncSessionLocal() as db:
            await knowledge_service.import_structure(
                db, project_id=project_id, payload=KnowledgeImportIn(**STRUCTURE)
            )
            item = (await knowledge_service.list_items(db, project_id=project_id))[0]
            for _ in range(2):  # one attempt, written twice
                await knowledge_service.record_evidence(
                    db,
                    project_id=project_id,
                    user_id=user_id,
                    payload=KnowledgeEvidenceIn(
                        project_id=project_id,
                        item_id=item.id,
                        verdict="correct",
                        attempt_no=1,
                        transfer=True,
                    ),
                )

    run(_seed())
    yield user_id, project_id

    async def _drop():
        async with engine.begin() as conn:
            await conn.execute(text("delete from auth.users where id = :id"), {"id": user_id})

    run(_drop())


def test_to_records_carries_the_feature_row(seeded):
    user_id, project_id = seeded

    async def _load():
        async with AsyncSessionLocal() as db:
            rows = await knowledge_service.list_evidence(
                db, project_id=project_id, user_id=user_id
            )
            features = await knowledge_service.list_features(db, [row.id for row in rows])
            return knowledge_audit_service.to_records(rows, features)

    records = run(_load())
    assert len(records) == 2
    assert all(isinstance(record, AuditRecord) for record in records)
    assert all(record.evidence.attempt_no == 1 for record in records)
    assert all(record.evidence.transfer is True for record in records)


def test_the_audit_counts_the_same_attempt_as_one_like_production_does(seeded):
    """The regression this file exists for: one attempt, two rows, one record."""

    user_id, project_id = seeded

    async def _both():
        async with AsyncSessionLocal() as db:
            state, _fringes, _items, _edges = await knowledge_service.compute_state(
                db, project_id=project_id, user_id=user_id
            )
            report = await knowledge_audit_service.audit_scope(
                db, project_id=project_id, user_id=user_id
            )
            return state, report

    state, report = run(_both())
    assert state.duplicate_attempts == 1
    # The number a P0 report would quote, which must not contradict the derivation.
    assert report.invariants.attempts_collapsed == 1
    assert report.coverage.records_max == 1
