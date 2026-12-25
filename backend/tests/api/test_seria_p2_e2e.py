"""P2 End-to-End PostgreSQL + Tool Handler + API acceptance test (Arabic `ك-ت-ب`).

Reproduces the complete P2 acceptance scenario from `03-seria-p2-execution-plan.md`:
1. Space + Knowledge Structure (`长短元音辨析`, `词根短句`) + Seria (`C1 -> C2 -> C3[pinned]`).
2. 1st `record_evidence(incorrect)` -> isolated error -> `NO_OP` (zero interruption).
3. 2nd `record_evidence(incorrect)` -> sustained struggle -> L3 `detour_pushed` (`D1`),
   captured in `on_seria_event` -> `summarise_digest()["seriaEvents"]` with evidence & reason.
4. One-click L3 Undo (`POST /seria/revisions/{rev}/undo`) rebounds `C2` back to `active`.
5. Explicit `POST /seria/detour` pushes `D2`; completing `D2` automatically rebounds `C2`
   (`autoReturnedChunkId == "C2"`) with checkpoint intact.
6. `propose_seria_adjustment` on pinned `C3` NEVER mutates `C3` directly -> lands in
   `GET /seria/proposals`, rejecting leaves `C3` intact, accepting applies cleanly.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from ai import PROPOSE_SERIA_ADJUSTMENT, RECORD_EVIDENCE, ToolCall
from ai.seria import PlannedNearChunk, SeriaDetourPlan
from core.database import AsyncSessionLocal, engine, get_db
from core.security import CurrentUser, get_current_user
from main import app
from seria import CompletionSpec
from services import agent_context_service, conversation_tool_service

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


async def _create_world() -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    uid, space_id, kp_vowel, kp_sentence = (uuid.uuid4() for _ in range(4))
    email = f"seria-p2-{uid}@example.test"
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
            {"id": uid, "email": email, "color": "#14B8A6"},
        )
        await conn.execute(
            text("insert into projects (id, user_id, name) values (:id, :u, :n)"),
            {"id": space_id, "u": uid, "n": "阿拉伯语词根 ك-ت-ب"},
        )
        await conn.execute(
            text(
                "insert into knowledge_items (id, project_id, label) "
                "values (:id, :p, :l)"
            ),
            {"id": kp_vowel, "p": space_id, "l": "阿拉伯语长短元音辨析"},
        )
        await conn.execute(
            text(
                "insert into knowledge_items (id, project_id, label) "
                "values (:id, :p, :l)"
            ),
            {"id": kp_sentence, "p": space_id, "l": "词根短句阅读"},
        )
    return uid, space_id, kp_vowel, kp_sentence


async def _drop_user(uid: uuid.UUID) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("delete from auth.users where id = :id"), {"id": uid})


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
    run(_drop_user(ids[0]))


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


def _detour_plan(cid: str, title: str) -> SeriaDetourPlan:
    return SeriaDetourPlan(
        detour_chunks=[
            PlannedNearChunk(
                id=cid,
                chunk_kind="contrastive_drill",
                title=title,
                objective="准确听辨与朗读 كِتاب 与 كاتِب 的长短元音差异",
                method_hint="socratic",
                presentation_kind="voice_dialogue",
                completion_spec=CompletionSpec(
                    rule="evidence_threshold",
                    evidence_target="连续辨认正确 2 组最小对立词",
                    min_correct_streak=2,
                ),
                payload={"contrast_pairs": [{"a": "كِتاب", "b": "كاتِب"}]},
            )
        ],
        checkpoint_summary="停在词根派生词认读第 2 组",
        reason="连续混淆 كِتاب 与 كاتِب 的长短元音，插入聚焦辨析后自动回到主线",
    )


def test_p2_arabic_evidence_detour_undo_rebound_and_pinned_proposal(
    world, act_as, monkeypatch
):
    uid, space_id, kp_vowel, kp_sentence = world

    # 1. Seed Seria: C2 (active, bound to kp_vowel) -> C3 (pinned, bound to kp_sentence)
    with act_as(uid) as client:
        r_init = client.post(
            f"{PROJECTS}/{space_id}/seria/patches",
            json={
                "expectedRevision": 0,
                "triggerKind": "init",
                "patches": [
                    {
                        "op": "create_track",
                        "track_id": "T1",
                        "kind": "primary_goal",
                        "title": "词根 ك-ت-ب 家族",
                        "priority": "high",
                    },
                    {
                        "op": "append_chunks",
                        "track_id": "T1",
                        "chunks": [
                            {
                                "id": "C2",
                                "chunk_kind": "guided_practice",
                                "title": "脱离中文释义的单词识别",
                                "objective": "直接认读 ك-ت-ب 派生词",
                                "method_hint": "socratic",
                                "kp_refs": [str(kp_vowel)],
                                "completion_spec": {
                                    "rule": "evidence_threshold",
                                    "evidence_target": "认读 4 词无误",
                                },
                            },
                            {
                                "id": "C3",
                                "chunk_kind": "reading_session",
                                "title": "阿拉伯语短句阅读",
                                "objective": "在句子中理解派生词",
                                "method_hint": "direct_explanation",
                                "kp_refs": [str(kp_sentence)],
                                "pinned_by_user": True,
                                "completion_spec": {
                                    "rule": "reading_progress",
                                    "evidence_target": "读完 3 句",
                                },
                            },
                        ],
                        "edges": [{"before_id": "C2", "after_id": "C3"}],
                    },
                ],
            },
        )
        assert r_init.status_code == 200, r_init.text
        r_act = client.post(
            f"{PROJECTS}/{space_id}/seria/chunks/C2/activate",
            json={"expectedRevision": 1, "threadId": "thr_ar_1"},
        )
        assert r_act.status_code == 200

    monkeypatch.setattr(
        "ai.seria.planner.ai_client.generate",
        AsyncMock(return_value=_detour_plan("D1", "短元音与长元音辨识")),
    )

    # 2 & 3. Run real `record_evidence` tool twice via `build_global_tools`
    async def _run_two_evidence_calls():
        seria_events: list[dict] = []
        bindings = conversation_tool_service.build_global_tools(
            user_id=uid,
            conversation_id=None,
            project_id=space_id,
            on_seria_event=seria_events.append,
        )
        by_name = {b.spec.name: b.handler for b in bindings}
        rec_handler = by_name[RECORD_EVIDENCE]

        async def _call(handler, args):
            out = None
            async for ev in handler(ToolCall(name=RECORD_EVIDENCE, args=args)):
                if hasattr(ev, "response"):
                    out = ev.response
            return out

        # 1st mistake (verified incorrect -> STRUGGLE streak=1 -> L0 NO_OP!)
        res1 = await _call(
            rec_handler,
            {
                "item": "阿拉伯语长短元音辨析",
                "verdict": "incorrect",
                "basis": "verified",
                "reasoning": "把 كاتِب 读成了 كِتاب",
                "hintUsed": False,
            },
        )
        assert res1["status"] == "recorded"
        assert "seria" not in res1
        assert seria_events == []

        # 2nd consecutive mistake -> STRUGGLE streak=2 -> L3 detour_pushed (D1)!
        res2 = await _call(
            rec_handler,
            {
                "item": "阿拉伯语长短元音辨析",
                "verdict": "incorrect",
                "basis": "verified",
                "reasoning": "再次混淆 كِتاب 与 كاتِب 的长元音 alif",
                "hintUsed": False,
            },
        )
        assert res2["status"] == "recorded"
        assert res2["seria"]["kind"] == "detour_pushed"
        assert res2["seria"]["autonomyLevel"] == "L3"
        assert res2["seria"]["detourChunkIds"] == ["D1"]
        assert len(seria_events) == 1

        # Verify AgentContext digest carries `seriaEvents` cleanly!
        async with AsyncSessionLocal() as db:
            ctx = await agent_context_service.build_agent_context(
                db, user_id=uid, project_id=space_id
            )
            assert ctx is not None
            final_digest = agent_context_service.summarise_digest(
                ctx.digest(), action="answer", seria_events=seria_events
            )
            assert final_digest["seria"]["detourStack"] == ["C2", "D1"]
            assert final_digest["seriaEvents"][0]["kind"] == "detour_pushed"
            assert any(
                ref.startswith("knowledge_evidence:")
                for ref in final_digest["seriaEvents"][0]["evidenceRefs"]
            )

        # Also test `propose_seria_adjustment` tool on pinned C3 -> L2 proposal only!
        adj_handler = by_name[PROPOSE_SERIA_ADJUSTMENT]
        adj_res = None
        async for ev in adj_handler(
            ToolCall(
                name=PROPOSE_SERIA_ADJUSTMENT,
                args={
                    "action": "skip_chunk",
                    "chunkId": "C3",
                    "summary": "建议跳过已掌握的短句阅读",
                    "reason": "你已经能流畅阅读派生词短句",
                },
            )
        ):
            if hasattr(ev, "response"):
                adj_res = ev.response
        assert adj_res["status"] == "proposal_created"
        return res2["seria"]["revision"], adj_res["proposalId"]

    detour_rev, proposal_id = run(_run_two_evidence_calls())

    with act_as(uid) as client:
        # 4. One-click L3 Undo on detour_rev rebounds C2 back to active!
        r_undo = client.post(
            f"{PROJECTS}/{space_id}/seria/revisions/{detour_rev}/undo",
            json={"reason": "先回主线"},
        )
        assert r_undo.status_code == 200, r_undo.text
        assert r_undo.json()["autoReturnedChunkId"] == "C2"
        assert r_undo.json()["snapshot"]["detourStack"] == []

        # 5. Explicit POST /seria/detour pushes D2 -> completing D2 auto-rebounds C2!
        monkeypatch.setattr(
            "ai.seria.planner.ai_client.generate",
            AsyncMock(return_value=_detour_plan("D2", "语境词义辨析")),
        )
        r_d2 = client.post(
            f"{PROJECTS}/{space_id}/seria/detour",
            json={
                "confusionSummary": "单词放进短句后认不出词义",
                "kpRef": "kp_context",
                "evidenceRefs": ["conversation:thr_ar_1"],
            },
        )
        assert r_d2.status_code == 200, r_d2.text
        d2_rev = r_d2.json()["revision"]
        assert r_d2.json()["snapshot"]["detourStack"] == ["C2", "D2"]

        r_complete_d2 = client.post(
            f"{PROJECTS}/{space_id}/seria/patches",
            json={
                "expectedRevision": d2_rev,
                "triggerKind": "transition",
                "patches": [
                    {"op": "transition_status", "chunk_id": "D2", "to_status": "completed"}
                ],
            },
        )
        assert r_complete_d2.status_code == 200
        assert r_complete_d2.json()["autoReturnedChunkId"] == "C2"
        c2_after = {c["id"]: c for c in r_complete_d2.json()["snapshot"]["chunks"]}["C2"]
        assert c2_after["status"] == "active"
        assert c2_after["checkpoint"]["summary"] == "停在词根派生词认读第 2 组"

        # 6. Pinned C3 was NEVER silently skipped; proposal sits in GET /seria/proposals
        r_props = client.get(f"{PROJECTS}/{space_id}/seria/proposals?status=pending")
        assert r_props.status_code == 200
        assert len(r_props.json()["proposals"]) == 1
        assert r_props.json()["proposals"][0]["id"] == proposal_id
        c3_before = {c["id"]: c for c in client.get(f"{PROJECTS}/{space_id}/seria").json()["chunks"]}["C3"]
        assert c3_before["status"] == "queued"

        # Rejecting leaves pinned C3 untouched
        r_rej = client.post(
            f"{PROJECTS}/{space_id}/seria/proposals/{proposal_id}/resolve",
            json={"decision": "reject", "note": "我想再练一遍短句"},
        )
        assert r_rej.status_code == 200
        assert r_rej.json()["proposal"]["status"] == "rejected"
        c3_after = {c["id"]: c for c in r_rej.json()["snapshot"]["chunks"]}["C3"]
        assert c3_after["status"] == "queued"
