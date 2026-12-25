"""End-to-end PostgreSQL store + FastAPI API tests for Seria P0.

Tests against a real Postgres instance (skips cleanly if unreachable, matching
`tests/api/test_space_goals_api.py`). Covers:
- Ownership / IDOR boundary (user_b gets 404 on user_a's Space).
- Empty Space GET (rev 0), manual patch application, activate, checkpoint/pause,
  resume, and 3-view projections (grid / canvas / wandering).
- Optimistic lock 409 (`stale_revision`) on outdated `expectedRevision`.
- Method registry DI validation (unknown `methodHint` -> 422).
- L2 proposal queue (`store.commit_patches` escalation -> `GET /seria` ->
  `POST /proposals/{id}/resolve` reject & accept).
- L3 revision audit ledger & `POST /revisions/{rev}/undo` (including double-undo 422).
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from ai.methods import method_names
from core.database import AsyncSessionLocal, engine, get_db
from core.security import CurrentUser, get_current_user
from main import app
from seria import (
    ChunkDraft,
    CompletionSpec,
    PatchBatchRequest,
    PushDetourPatch,
    ReorderChunksPatch,
    commit_patches,
)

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
    user_a, user_b, space_a = (uuid.uuid4() for _ in range(3))
    async with engine.begin() as conn:
        for uid, tag in ((user_a, "a"), (user_b, "b")):
            email = f"seria-{tag}-{uid}@example.test"
            await conn.execute(
                text("insert into auth.users (id, email) values (:id, :email)"),
                {"id": uid, "email": email},
            )
            await conn.execute(
                text(
                    "insert into profiles (id, email, avatar_color) "
                    "values (:id, :email, :color)"
                ),
                {"id": uid, "email": email, "color": "#0EA5E9"},
            )
        await conn.execute(
            text("insert into projects (id, user_id, name) values (:id, :u, :n)"),
            {"id": space_a, "u": user_a, "n": "Seria Calculus Space"},
        )
    return user_a, user_b, space_a


async def _drop_users(*user_ids: uuid.UUID) -> None:
    async with engine.begin() as conn:
        for uid in user_ids:
            await conn.execute(
                text("delete from auth.users where id = :id"), {"id": uid}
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

    ids = run(_create_world())
    yield ids
    run(_drop_users(ids[0], ids[1]))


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


def _init_payload() -> dict:
    return {
        "expectedRevision": 0,
        "triggerKind": "init",
        "reason": "bootstrap seria space",
        "patches": [
            {
                "op": "create_track",
                "track_id": "T1",
                "kind": "primary_goal",
                "title": "不定积分",
                "priority": "high",
            },
            {
                "op": "append_chunks",
                "track_id": "T1",
                "chunks": [
                    {
                        "id": "C1",
                        "chunk_kind": "guided_practice",
                        "title": "换元法复习",
                        "objective": "掌握第一类换元积分",
                        "method_hint": "socratic",
                        "presentation_kind": "terrafly_board",
                        "completion_spec": {
                            "rule": "evidence_threshold",
                            "evidence_target": "完成 2 道练习",
                            "min_correct_streak": 2,
                        },
                    },
                    {
                        "id": "C2",
                        "chunk_kind": "reading_session",
                        "title": "论文核心段精读",
                        "objective": "读懂分部积分证明",
                        "method_hint": "direct_explanation",
                        "presentation_kind": "pdf_reader",
                        "completion_spec": {
                            "rule": "reading_progress",
                            "evidence_target": "读完第 3-4 页",
                        },
                        "payload": {"document_ref": "paper.pdf", "page_range": "3-4"},
                    },
                ],
                "edges": [{"before_id": "C1", "after_id": "C2"}],
            },
        ],
    }


def test_idor_isolation_and_empty_get(world, act_as):
    user_a, user_b, space_a = world

    with act_as(user_a) as client_a:
        r = client_a.get(f"{PROJECTS}/{space_a}/seria")
        assert r.status_code == 200
        body = r.json()
        assert body["revision"] == 0
        assert body["chunks"] == []

    with act_as(user_b) as client_b:
        assert client_b.get(f"{PROJECTS}/{space_a}/seria").status_code == 404
        assert (
            client_b.post(f"{PROJECTS}/{space_a}/seria/patches", json=_init_payload()).status_code
            == 404
        )


def test_full_api_lifecycle_optimistic_lock_and_projections(world, act_as):
    user_a, _, space_a = world

    with act_as(user_a) as client:
        # 1. Init rev 0 -> 1
        r1 = client.post(f"{PROJECTS}/{space_a}/seria/patches", json=_init_payload())
        assert r1.status_code == 200, r1.text
        d1 = r1.json()
        assert d1["revision"] == 1
        assert d1["snapshot"]["readyFrontier"][0]["chunk_id"] == "C1"

        # 2. Stale revision -> 409
        r_stale = client.post(
            f"{PROJECTS}/{space_a}/seria/chunks/C1/activate",
            json={"expectedRevision": 0, "threadId": "thr_1"},
        )
        assert r_stale.status_code == 409
        assert r_stale.json()["detail"]["code"] == "stale_revision"

        # 3. Unknown method_hint rejected via real method_names() DI -> 422
        r_bad_method = client.post(
            f"{PROJECTS}/{space_a}/seria/patches",
            json={
                "expectedRevision": 1,
                "patches": [
                    {
                        "op": "append_chunks",
                        "track_id": "T1",
                        "chunks": [
                            {
                                "id": "C_bad",
                                "chunk_kind": "concept_intro",
                                "title": "非法教法",
                                "objective": "测试注册表",
                                "method_hint": "not_a_real_method",
                                "completion_spec": {
                                    "rule": "user_confirmed",
                                    "evidence_target": "ok",
                                },
                            }
                        ],
                    }
                ],
            },
        )
        assert r_bad_method.status_code == 422
        assert r_bad_method.json()["detail"]["code"] == "seria_validation_failed"

        # 4. Activate C1 (rev 1 -> 2), then checkpoint & pause (rev 2 -> 3)
        r2 = client.post(
            f"{PROJECTS}/{space_a}/seria/chunks/C1/activate",
            json={"expectedRevision": 1, "threadId": "thr_1"},
        )
        assert r2.status_code == 200
        assert r2.json()["revision"] == 2

        r3 = client.post(
            f"{PROJECTS}/{space_a}/seria/chunks/C1/checkpoint",
            json={
                "expectedRevision": 2,
                "pause": True,
                "checkpoint": {
                    "thread_id": "thr_1",
                    "step_index": 2,
                    "surface_state_ref": "board:frame-2",
                    "summary": "换元例题做了 1 道",
                },
            },
        )
        assert r3.status_code == 200
        assert r3.json()["revision"] == 3
        assert "thread_exited" in r3.json()["snapshot"]["dirtyFlags"]

        # 5. Projections (grid / canvas / wandering)
        for mode in ("grid", "canvas", "wandering"):
            rp = client.get(f"{PROJECTS}/{space_a}/seria/projections?mode={mode}")
            assert rp.status_code == 200
            assert rp.json()["mode"] == mode


def test_l2_proposal_resolve_and_l3_detour_undo(world, act_as):
    user_a, _, space_a = world

    with act_as(user_a) as client:
        r_init = client.post(f"{PROJECTS}/{space_a}/seria/patches", json=_init_payload())
        assert r_init.status_code == 200
        # User pins C2 (rev 1 -> 2) and activates C1 (rev 2 -> 3)
        r_pin = client.post(
            f"{PROJECTS}/{space_a}/seria/patches",
            json={
                "expectedRevision": 1,
                "patches": [
                    {"op": "set_pin", "chunk_id": "C2", "pinned": True},
                    {
                        "op": "transition_status",
                        "chunk_id": "C1",
                        "to_status": "active",
                        "thread_id": "thr_1",
                    },
                ],
            },
        )
        assert r_pin.status_code == 200
        assert r_pin.json()["revision"] == 2

    # Autonomous L3 detour push in-process (rev 2 -> 3) + autonomous reorder of pinned C2 -> L2 proposal
    async def _agent_actions() -> uuid.UUID:
        async with AsyncSessionLocal() as db:
            # L3 detour succeeds directly -> rev 3
            res_detour, prop0 = await commit_patches(
                db,
                space_id=space_a,
                user_id=user_a,
                request=PatchBatchRequest(
                    expected_revision=2,
                    actor="global_agent",
                    autonomy_level="L3",
                    trigger_kind="detour",
                    reason="混淆三角换元，先做对比辨析",
                    patches=[
                        PushDetourPatch(
                            target_chunk_id="C1",
                            detour_chunks=[
                                ChunkDraft(
                                    id="D1",
                                    chunk_kind="contrastive_drill",
                                    title="三角换元辨析",
                                    objective="区分 sin/tan 换元适用形式",
                                    method_hint="direct_explanation",
                                    completion_spec=CompletionSpec(
                                        rule="evidence_threshold",
                                        evidence_target="答对 2 组对比",
                                        min_correct_streak=2,
                                    ),
                                )
                            ],
                            reason="三角换元易混",
                        )
                    ],
                ),
                known_methods=method_names(),
            )
            assert res_detour.applied is True
            assert prop0 is None
            assert res_detour.new_state.revision == 3

            # Autonomous reorder touching pinned C2 -> escalates to L2 proposal
            res_prop, prop = await commit_patches(
                db,
                space_id=space_a,
                user_id=user_a,
                request=PatchBatchRequest(
                    expected_revision=3,
                    actor="offline_replan",
                    autonomy_level="L3",
                    trigger_kind="offline_replan",
                    reason="建议调整 C2 与 C1 顺序",
                    patches=[
                        ReorderChunksPatch(track_id="T1", ordered_ids=["C2", "C1"])
                    ],
                    allow_l2_escalation=True,
                    proposal_summary="将 C2 调整到前面",
                ),
                known_methods=method_names(),
            )
            assert res_prop.applied is False
            assert res_prop.escalated_to_proposal is True
            assert prop is not None
            return prop.id

    proposal_id = run(_agent_actions())

    with act_as(user_a) as client:
        # Pending proposal visible via GET /seria
        snap = client.get(f"{PROJECTS}/{space_a}/seria").json()
        assert len(snap["pendingProposals"]) == 1
        assert snap["detourStack"] == ["C1", "D1"]

        # Undo L3 detour (rev 3 -> rev 4) rebounds C1 back to active!
        r_undo = client.post(
            f"{PROJECTS}/{space_a}/seria/revisions/3/undo",
            json={"reason": "我自己已经明白了"},
        )
        assert r_undo.status_code == 200, r_undo.text
        assert r_undo.json()["revision"] == 4
        assert r_undo.json()["autoReturnedChunkId"] == "C1"

        # Second undo on same rev 3 -> 422 undo_not_allowed
        r_undo2 = client.post(f"{PROJECTS}/{space_a}/seria/revisions/3/undo")
        assert r_undo2.status_code == 422
        assert r_undo2.json()["detail"]["code"] == "undo_not_allowed"

        # Reject L2 proposal
        r_reject = client.post(
            f"{PROJECTS}/{space_a}/seria/proposals/{proposal_id}/resolve",
            json={"decision": "reject", "note": "保留我手动排的顺序"},
        )
        assert r_reject.status_code == 200
        assert r_reject.json()["proposal"]["status"] == "rejected"
        assert r_reject.json()["applied"] is False

        # Audit ledger has revisions 4, 3, 2, 1
        r_revs = client.get(f"{PROJECTS}/{space_a}/seria/revisions")
        assert r_revs.status_code == 200
        assert [r["revision"] for r in r_revs.json()["revisions"]] == [4, 3, 2, 1]


def test_l2_proposal_accept_applies_pinned_change(world, act_as):
    user_a, _, space_a = world

    with act_as(user_a) as client:
        assert (
            client.post(f"{PROJECTS}/{space_a}/seria/patches", json=_init_payload()).status_code
            == 200
        )
        # User pins C2 (rev 1 -> 2)
        assert (
            client.post(
                f"{PROJECTS}/{space_a}/seria/patches",
                json={
                    "expectedRevision": 1,
                    "patches": [{"op": "set_pin", "chunk_id": "C2", "pinned": True}],
                },
            ).status_code
            == 200
        )

    # Agent proposes updating pinned C2's title -> escalates to L2 proposal
    async def _create_proposal() -> uuid.UUID:
        async with AsyncSessionLocal() as db:
            from seria import ChunkMetaUpdate, UpdateChunkMetaPatch

            res, prop = await commit_patches(
                db,
                space_id=space_a,
                user_id=user_a,
                request=PatchBatchRequest(
                    expected_revision=2,
                    actor="global_agent",
                    autonomy_level="L3",
                    trigger_kind="offline_replan",
                    reason="建议细化 C2 标题并切换为苏格拉底引导",
                    patches=[
                        UpdateChunkMetaPatch(
                            chunk_id="C2",
                            patch_fields=ChunkMetaUpdate(
                                title="论文分部积分证明（苏格拉底精读）",
                                method_hint="socratic",
                            ),
                        )
                    ],
                    allow_l2_escalation=True,
                    proposal_summary="更新已固定的 C2 标题与教法",
                ),
                known_methods=method_names(),
            )
            assert res.applied is False
            assert res.escalated_to_proposal is True
            assert prop is not None
            return prop.id

    proposal_id = run(_create_proposal())

    with act_as(user_a) as client:
        r_acc = client.post(
            f"{PROJECTS}/{space_a}/seria/proposals/{proposal_id}/resolve",
            json={"decision": "accept", "note": "可以，按这个改"},
        )
        assert r_acc.status_code == 200, r_acc.text
        body = r_acc.json()
        assert body["applied"] is True
        assert body["revision"] == 3
        assert body["proposal"]["status"] == "accepted"
        assert body["proposal"]["applied_revision"] == 3
        chunks_by_id = {c["id"]: c for c in body["snapshot"]["chunks"]}
        assert chunks_by_id["C2"]["title"] == "论文分部积分证明（苏格拉底精读）"
        assert chunks_by_id["C2"]["method_hint"] == "socratic"

        # Resolving an already-accepted proposal again -> 422
        r_again = client.post(
            f"{PROJECTS}/{space_a}/seria/proposals/{proposal_id}/resolve",
            json={"decision": "reject"},
        )
        assert r_again.status_code == 422
        assert r_again.json()["detail"]["code"] == "proposal_invalid_state"
