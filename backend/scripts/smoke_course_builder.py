"""Course builder smoke on the real database, through the HTTP endpoints.

Run (from backend/), with a profile that has no schedule tasks yet (the
script refuses otherwise):
    uv run python scripts/smoke_course_builder.py --user-id <profile uuid>
    uv run python scripts/smoke_course_builder.py --user-id <profile uuid> --real-ai
    uv run python scripts/smoke_course_builder.py --user-id <profile uuid> --backup-only
    uv run python scripts/smoke_course_builder.py --user-id <profile uuid> --via-worker
(--via-worker needs Redis and a worker: uv run celery -A tasks.celery_app worker)

Default: a scripted fake model (the framework's FunctionModel behind the real
ai_client, so checks, redos and errors run for real) answers from the
sentence-to-schedule doc's samples; the usage ledger is captured in memory.
Builds run inline: the endpoints' `launch` records (course_id, run_id) and
the script runs course_builder.run itself, so it can check that no pooled
connection is checked out while a model is answering.

--real-ai: one complete build of Xiao Lin's course on the default models
(the questionnaire answered with each question's first option), reporting
every call's time, redos and tokens, the ledger rows for the course, and the
raw questionnaire / knowledge map / syllabus (also written to
/tmp/course_builder_real_ai.json).

Every course, schedule task and processing record it creates is removed at
the end; ledger rows of a real run are kept (they are real spend).
"""

import argparse
import asyncio
import json
import logging
import sys
import time
import uuid
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from sqlalchemy import delete, event, func, select, text, update

import ai.client as ai_client_module
import ai.usage as ai_usage_module
from ai import AIUseCase
from api.v1.course_builds import get_launch
from core.database import AsyncSessionLocal, engine
from core.security import CurrentUser, get_current_user
from core.transaction import lock_in_transaction, transaction
from main import app
from models.ai_usage_log import AiUsageLog
from models.course import Course
from models.course_build import CourseBuild
from models.schedule_overdue_record import ScheduleOverdueRecord
from models.schedule_task import ScheduleTask
from services import course_builder, course_library
from services.schedule_sources import register_schedule_sources
from tests.course_builder import samples as s

FAILURES: list[str] = []
STATEMENTS = 0
LIN_WORDS = s.samples()["questionnaires"]["lin"]["words"]
WORKDAYS_1M = {"weekdays": [0, 1, 2, 3, 4], "period": "1m", "endDate": ""}


SCENARIO = [""]
DOUBLE_DELIVERY = "the same run delivered twice at once"
STARTED = time.monotonic()
# Progress: sections done / sections in this mode (set in main).
SECTIONS = {"done": 0, "total": 0}
FAKE_SECTIONS = 15


def elapsed() -> str:
    return f"[{time.monotonic() - STARTED:6.1f}s]"


def check(condition: bool, label: str) -> None:
    print(f"{elapsed()} " + ("PASS " if condition else "FAIL ") + label)
    if not condition:
        FAILURES.append(label)


def section(title: str) -> None:
    SCENARIO[0] = title
    SECTIONS["done"] += 1
    print(f"\n{elapsed()} # ({SECTIONS['done']}/{SECTIONS['total']}) {title}")


@event.listens_for(engine.sync_engine, "before_cursor_execute")
def _count(*_args: Any) -> None:
    global STATEMENTS
    STATEMENTS += 1


def checked_out() -> int:
    return engine.pool.checkedout()  # type: ignore[attr-defined]


# ---------- launch: record, run inline ----------


class Launcher:
    def __init__(self) -> None:
        self.queued: list[tuple[uuid.UUID, uuid.UUID]] = []
        self.broken = False

    def __call__(self, course_id: uuid.UUID, run_id: uuid.UUID) -> None:
        if self.broken:
            raise ConnectionError("broker unreachable (smoke)")
        self.queued.append((course_id, run_id))

    async def drain(self) -> list[str]:
        outcomes = []
        while self.queued:
            course_id, run_id = self.queued.pop(0)
            print(f"{elapsed()}      run started (course {str(course_id)[:8]})")
            outcomes.append(await course_builder.run(course_id, run_id))
            print(f"{elapsed()}      run ended: {outcomes[-1]}")
        return outcomes


LAUNCH = Launcher()


# ---------- the scripted model ----------


class FakeAI:
    def __init__(self) -> None:
        self.answers: dict[AIUseCase, list[Any]] = defaultdict(list)
        self.requests: dict[AIUseCase, int] = defaultdict(int)
        # (scenario, use case, connections checked out) per model request
        self.pool_during_calls: list[tuple[str, str, int]] = []
        self.ledger: list[dict[str, Any]] = []

    def install(self) -> None:
        async def persist(record: dict[str, Any], **ids: Any) -> None:
            self.ledger.append({**record, **ids})

        ai_usage_module._persist = persist  # type: ignore[assignment]
        ai_client_module.resolve = self.model_for  # type: ignore[assignment]

    def answer(self, use_case: AIUseCase, *answers: Any) -> None:
        self.answers[use_case].extend(answers)

    def model_for(self, use_case: AIUseCase) -> FunctionModel:
        def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            self.pool_during_calls.append((SCENARIO[0], use_case.value, checked_out()))
            self.requests[use_case] += 1
            answer = self.answers[use_case].pop(0)
            if isinstance(answer, BaseException):
                raise answer
            args = answer.model_dump() if isinstance(answer, BaseModel) else answer
            if info.output_tools:
                return ModelResponse(parts=[ToolCallPart(info.output_tools[0].name, args)])
            return ModelResponse(parts=[TextPart(content=json.dumps(args, ensure_ascii=False))])

        return FunctionModel(respond)

    def total(self) -> int:
        return sum(self.requests.values())


def queue_map_and_syllabus(fake: FakeAI, *, gaps: bool = True) -> None:
    """Draw (draft, then 图一), redraw (图二 or 图一 again), ruling (gap 3
    missing, then the doc's), syllabus (draft, then the doc's)."""
    fake.answer(AIUseCase.COURSE_MAP_DRAW, s.draw_output("draft"), s.draw_output("one"))
    if gaps:
        fake.answer(AIUseCase.COURSE_MAP_REDRAW, s.redraw_output("two"))
        fake.answer(AIUseCase.COURSE_MAP_RULING, s.ruling("A", "A"), s.ruling("A", "A", "C"))
    else:
        fake.answer(AIUseCase.COURSE_MAP_REDRAW, s.redraw_output("one"))
    fake.answer(AIUseCase.COURSE_SYLLABUS, s.syllabus_output("syllabus_draft"), s.syllabus_output())


# ---------- helpers ----------


def answers_body(pairs: list[tuple[str, str]], submit: bool) -> dict[str, Any]:
    return {"answers": [{"questionId": q, "answer": a} for q, a in pairs], "submit": submit}


def round_url(course_id: str, round_number: int) -> str:
    return f"/api/v1/courses/{course_id}/build/questionnaire/rounds/{round_number}/answers"


async def work_of(course_id: uuid.UUID) -> dict[str, Any]:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(CourseBuild.work_json).where(CourseBuild.course_id == course_id))).scalar_one()


async def course_info(user_id: uuid.UUID, course_id: uuid.UUID) -> course_library.CourseInfo:
    async with AsyncSessionLocal() as db:
        info = await course_library.get_course(db, user_id=user_id, course_id=course_id)
    assert info is not None
    return info


async def course_tasks(user_id: uuid.UUID, course_id: uuid.UUID) -> int:
    async with AsyncSessionLocal() as db:
        return (
            await db.execute(
                select(func.count())
                .select_from(ScheduleTask)
                .where(
                    ScheduleTask.user_id == user_id,
                    ScheduleTask.source_kind == "course",
                    ScheduleTask.source_id == str(course_id),
                )
            )
        ).scalar_one()


async def task_days(user_id: uuid.UUID, course_id: uuid.UUID) -> list[str]:
    """The course's task days in lesson order, as yyyy-MM-dd."""
    async with AsyncSessionLocal() as db:
        days = (
            await db.execute(
                select(ScheduleTask.planned_date)
                .where(
                    ScheduleTask.user_id == user_id,
                    ScheduleTask.source_kind == "course",
                    ScheduleTask.source_id == str(course_id),
                )
                .order_by(ScheduleTask.sequence)
            )
        ).scalars()
        return [day.isoformat() for day in days]


async def user_course_count(user_id: uuid.UUID) -> int:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(func.count()).select_from(Course).where(Course.user_id == user_id))).scalar_one()


class HeldScheduleLock:
    """Another session holding the user's schedule lock until released."""

    def __init__(self, user_id: uuid.UUID) -> None:
        self.user_id = user_id
        self.release = asyncio.Event()
        self.taken = asyncio.Event()
        self.task: asyncio.Task[None] | None = None

    async def _hold(self) -> None:
        async with AsyncSessionLocal() as db, transaction(db):
            await lock_in_transaction(db, f"schedule:{self.user_id}")
            self.taken.set()
            await self.release.wait()

    async def __aenter__(self) -> "HeldScheduleLock":
        self.task = asyncio.create_task(self._hold())
        await self.taken.wait()
        return self

    async def __aexit__(self, *_exc: Any) -> None:
        self.release.set()
        assert self.task is not None
        await self.task


# ---------- fake-AI scenarios ----------


async def xiao_lin(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID]) -> uuid.UUID:
    section("小林: from one sentence to confirmed and placed")
    request_id = f"lin-{uuid.uuid4().hex[:8]}"
    body = {"text": LIN_WORDS, "volume": "medium", "schedule": WORKDAYS_1M, "requestId": request_id}
    response = await client.post("/api/v1/courses", json=body)
    check(response.status_code == 202, f"POST /courses: 202 ({response.status_code})")
    build = response.json()
    course_id = uuid.UUID(build["courseId"])
    created.append(course_id)
    check((build["step"], build["status"]) == ("intake", "running"), f"starts at intake, running ({build['step']}, {build['status']})")
    check(len(LAUNCH.queued) == 1, "one run launched after the commit")
    view = (await client.get(f"/api/v1/courses/{course_id}/schedule")).json()
    check(view == {"plan": WORKDAYS_1M, "periodStart": None, "periodEnd": None, "lessons": []}, f"GET schedule before confirming: the plan as sent, no lessons yet ({view})")

    fake.answer(AIUseCase.COURSE_INTAKE, s.intake_output("lin"))
    check(await LAUNCH.drain() == ["answer_round1"], "the run stops at round 1")
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    questions = build["questionnaire"]["questions"]
    check((build["step"], build["status"]) == ("answer_round1", "waiting_user"), "GET build: answer_round1, waiting_user")
    check([q["id"] for q in questions] == ["r1-1", "r1-2", "r1-3"], "three round 1 questions r1-1..r1-3")
    check(questions[0]["options"] == s.rows("lin", "② 第一轮")[0]["options"], "options as the AI wrote them")

    answers = [(f"r1-{i}", r["answer"]) for i, r in enumerate(s.rows("lin", "② 第一轮"), start=1)]
    response = await client.put(round_url(str(course_id), 1), json=answers_body(answers[:2], False))
    check(response.status_code == 200, "save two answers: 200")
    saved = [q["answer"] for q in response.json()["questionnaire"]["questions"]]
    check(saved == [answers[0][1], answers[1][1], None], "saved answers come back; the third is still open")
    response = await client.put(round_url(str(course_id), 1), json=answers_body([], True))
    check((response.status_code, response.json().get("detail")) == (422, "questionnaire_incomplete"), "submit with an open question: 422 questionnaire_incomplete")
    response = await client.put(round_url(str(course_id), 1), json=answers_body([("r2-1", "x")], False))
    check((response.status_code, response.json().get("detail")) == (422, "unknown_question"), "unknown question id: 422 unknown_question")
    response = await client.put(round_url(str(course_id), 2), json=answers_body([], False))
    check((response.status_code, response.json().get("detail")) == (409, "step_mismatch"), "round 2 before its time: 409 step_mismatch")
    response = await client.put(round_url(str(course_id), 1), json=answers_body(answers[2:], True))
    check(response.status_code == 202, "save the last answer and submit: 202")
    check((response.json()["step"], response.json()["status"]) == ("followup", "running"), "now followup, running")
    response = await client.put(round_url(str(course_id), 1), json=answers_body(answers[2:], True))
    check((response.status_code, response.json().get("detail")) == (409, "round_already_submitted"), "submit again: 409 round_already_submitted")

    fake.answer(AIUseCase.COURSE_FOLLOWUP, s.followup_output("lin"))
    check(await LAUNCH.drain() == ["answer_round2"], "the run stops at round 2")
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    check(build["questionnaire"]["round"] == 2 and len(build["questionnaire"]["questions"]) == 1, "round 2: one question")
    answers2 = [("r2-1", s.rows("lin", "④ 第二轮")[0]["answer"])]
    response = await client.put(round_url(str(course_id), 2), json=answers_body(answers2, True))
    check(response.status_code == 202 and response.json()["step"] == "draw_map", "submit round 2: 202, draw_map")
    info = await course_info(user_id, course_id)
    check(info.qa_pairs is not None and len(info.qa_pairs) == 8, f"8 qa pairs in the course library ({len(info.qa_pairs or [])})")
    expected_need = s.samples()["questionnaires"]["lin"]["need_text"]
    check(s.need_text(info.original_request, info.qa_pairs or []) == expected_need, "课程需求 equals the doc's sample")
    check("questionnaire" in await work_of(course_id), "the questionnaire stays after its pairs are handed over")
    build = response.json()
    rounds = build["submittedRounds"]
    check(
        [r["round"] for r in rounds] == [1, 2]
        and [q["answer"] for q in rounds[0]["questions"]] == [a for _, a in answers]
        and [q["answer"] for q in rounds[1]["questions"]] == [a for _, a in answers2],
        "build view: both submitted rounds with their answers",
    )
    check(
        build["originalRequest"] == LIN_WORDS and build["name"] is None and build["questionnaire"] is None,
        "build view: the original words, no name yet, no open round",
    )

    queue_map_and_syllabus(fake)
    before = dict(fake.requests)
    check(await LAUNCH.drain() == ["review"], "the run goes through map, check and syllabus to review")
    calls = {k.value: fake.requests[k] - before.get(k, 0) for k in fake.requests if fake.requests[k] - before.get(k, 0)}
    check(
        calls == {"course_map_draw": 2, "course_map_redraw": 1, "course_map_ruling": 2, "course_syllabus": 2},
        f"requests: draw 2, redraw 1, ruling 2, syllabus 2 ({calls})",
    )
    info = await course_info(user_id, course_id)
    check((info.counts.points, info.counts.edges, info.counts.lessons) == (16, 16, 7), f"16 points, 16 edges, 7 lessons ({info.counts})")
    check(info.name == s.samples()["syllabus"]["name"], "course name from the syllabus")
    async with AsyncSessionLocal() as db:
        km = await course_library.get_knowledge_map(db, user_id=user_id, course_id=course_id)
    assert km is not None
    name_of = {p.id: p.name for p in km.points}
    check(
        sorted((name_of[e.before], name_of[e.after]) for e in km.edges) == sorted(s.edges("checked")),
        "the stored edges are the doc's settled map",
    )
    work = await work_of(course_id)
    check("map_draft" not in work and "questionnaire" in work, "map draft cleared, the questionnaire still there")
    rows = [r for r in fake.ledger if r["course_id"] == str(course_id)]
    check(
        [r["use_case"] for r in rows]
        == ["course_intake", "course_followup", "course_map_draw", "course_map_redraw", "course_map_ruling", "course_syllabus"],
        "one ledger row per call, each with the course id",
    )

    async with AsyncSessionLocal() as db:
        before_statements = STATEMENTS
        view = await course_builder.get_build(db, user_id=user_id, course_id=course_id)
        check(STATEMENTS - before_statements == 2, f"get_build: {STATEMENTS - before_statements} statements")
    check((view.step, view.status) == ("review", "waiting_user"), "review, waiting_user")

    started = time.monotonic()
    response = await client.post(f"/api/v1/courses/{course_id}/build/confirm")
    build = response.json()
    check(response.status_code == 200 and (build["step"], build["status"]) == ("done", "done"), f"confirm (with placing): 200, done ({time.monotonic() - started:.1f}s)")
    check(
        set(build)
        == {"courseId", "step", "status", "error", "originalRequest", "name", "questionnaire", "submittedRounds", "updatedAt"},
        "the build view's fields (no schedule item)",
    )
    check(
        build["name"] == s.samples()["syllabus"]["name"] and len(build["submittedRounds"]) == 2,
        "done: the course name, both rounds still shown",
    )
    check(await course_tasks(user_id, course_id) == 7, "7 tasks in the schedule")
    days = await task_days(user_id, course_id)
    view = (await client.get(f"/api/v1/courses/{course_id}/schedule")).json()
    lessons = view["lessons"]
    check(
        [x["number"] for x in lessons] == list(range(1, 8))
        and [x["plannedDate"] for x in lessons] == days
        and all(x["status"] == "todo" for x in lessons),
        "GET schedule: the 7 lessons on the tasks' real days, all todo",
    )
    start = date.fromisoformat(view["periodStart"])
    check(view["plan"] == WORKDAYS_1M and view["periodEnd"] == (start + timedelta(days=29)).isoformat(), "plan as sent; period from the placing day, 1 个月 = 30 days")
    response = await client.post(f"/api/v1/courses/{course_id}/build/confirm")
    check(response.status_code == 200 and response.json()["step"] == "done", "confirm again: 200, done")
    check(await course_tasks(user_id, course_id) == 7 and await task_days(user_id, course_id) == days, "confirm again: same 7 tasks on the same days")
    response = await client.post(f"/api/v1/courses/{course_id}/build/retry")
    check(response.status_code == 202 and response.json()["status"] == "done" and not LAUNCH.queued, "retry on a done build: nothing starts")
    response = await client.post("/api/v1/courses", json=body)
    check(response.json()["courseId"] == str(course_id) and not LAUNCH.queued, "same requestId again: the same course, nothing launched")
    listed = [c["id"] for c in (await client.get("/api/v1/courses")).json()]
    check(str(course_id) in listed, "GET /courses lists it")
    return course_id


async def no_round1(client: AsyncClient, fake: FakeAI, created: list[uuid.UUID]) -> uuid.UUID:
    section("round 1 with no question goes straight to round 2")
    response = await client.post("/api/v1/courses", json={"text": "想学高一物理，基础还行，喜欢多举例子"})
    course_id = uuid.UUID(response.json()["courseId"])
    created.append(course_id)
    view = (await client.get(f"/api/v1/courses/{course_id}/schedule")).json()
    check(view == {"plan": None, "periodStart": None, "periodEnd": None, "lessons": []}, "不排期: GET schedule has no plan")
    fake.answer(AIUseCase.COURSE_INTAKE, s.all_slots_written())
    fake.answer(AIUseCase.COURSE_FOLLOWUP, s.followup_output("lin"))
    check(await LAUNCH.drain() == ["answer_round2"], "one run: intake then followup, stops at round 2")
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    check(build["step"] == "answer_round2" and build["questionnaire"]["round"] == 2, "GET build: round 2")
    check(build["submittedRounds"] == [], "round 1 had no question: no submitted round shown")
    return course_id


async def failures(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], course_b: uuid.UUID) -> uuid.UUID:
    section("check failed after every redo")
    response = await client.post("/api/v1/courses", json={"text": LIN_WORDS})
    course_id = uuid.UUID(response.json()["courseId"])
    created.append(course_id)
    fake.answer(AIUseCase.COURSE_INTAKE, *[s.intake_without("起点")] * 3)
    check(await LAUNCH.drain() == ["failed"], "the run fails")
    check(fake.requests[AIUseCase.COURSE_INTAKE] >= 3, "three requests (two redos)")
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    check((build["step"], build["status"]) == ("intake", "failed"), "GET build: intake, failed")
    check(build["error"] == {"code": "ai_output_rejected", "problems": ["固定槽位「起点」没有着落：既没有写成问答对，也没有出题"]}, "error: ai_output_rejected with the problem")
    info = await course_info(user_id, course_id)
    check(info.qa_pairs is None and await work_of(course_id) == {}, "nothing written")
    response = await client.post(f"/api/v1/courses/{course_id}/build/retry")
    check(response.status_code == 202 and response.json()["status"] == "running" and response.json()["error"] is None, "retry: 202, running, error cleared")
    fake.answer(AIUseCase.COURSE_INTAKE, s.intake_output("lin"))
    check(await LAUNCH.drain() == ["answer_round1"], "after retry: round 1")

    section("AI call failed")
    response = await client.put(round_url(str(course_b), 2), json=answers_body([("r2-1", "先学前两章")], True))
    check(response.status_code == 202, "course B submits round 2")
    fake.answer(AIUseCase.COURSE_MAP_DRAW, ModelHTTPError(status_code=400, model_name="fake", body="bad request"))
    check(await LAUNCH.drain() == ["failed"], "the run fails")
    build = (await client.get(f"/api/v1/courses/{course_b}/build")).json()
    check((build["step"], build["error"]["code"]) == ("draw_map", "ai_provider_error"), "draw_map, ai_provider_error")
    info = await course_info(user_id, course_b)
    check(info.counts.points == 0 and "map_draft" not in await work_of(course_b), "no map, no draft")
    await client.post(f"/api/v1/courses/{course_b}/build/retry")
    queue_map_and_syllabus(fake, gaps=False)
    rulings_before = fake.requests[AIUseCase.COURSE_MAP_RULING]
    check(await LAUNCH.drain() == ["review"], "after retry: through to review")
    check(fake.requests[AIUseCase.COURSE_MAP_RULING] == rulings_before, "no gaps: no ruling call")

    section("enqueue failed")
    LAUNCH.broken = True
    response = await client.post("/api/v1/courses", json={"text": LIN_WORDS, "schedule": {"weekdays": [5, 6], "period": "2w", "endDate": ""}})
    LAUNCH.broken = False
    build = response.json()
    course_c = uuid.UUID(build["courseId"])
    created.append(course_c)
    check(response.status_code == 202 and (build["status"], build["error"]["code"]) == ("failed", "enqueue_failed"), "202 with failed / enqueue_failed")
    response = await client.post(f"/api/v1/courses/{course_c}/build/retry")
    check(response.json()["status"] == "running" and len(LAUNCH.queued) == 1, "retry launches")
    fake.answer(AIUseCase.COURSE_INTAKE, s.intake_output("lin"))
    check(await LAUNCH.drain() == ["answer_round1"], "round 1")

    section("lease ran out; the old run comes back")
    answers = [(f"r1-{i}", r["answer"]) for i, r in enumerate(s.rows("lin", "② 第一轮"), start=1)]
    await client.put(round_url(str(course_c), 1), json=answers_body(answers, True))
    old = LAUNCH.queued.pop()
    async with AsyncSessionLocal() as db:
        await db.execute(update(CourseBuild).where(CourseBuild.course_id == course_c).values(lease_until=func.now() - text("interval '1 second'")))
        await db.commit()
    build = (await client.get(f"/api/v1/courses/{course_c}/build")).json()
    check((build["step"], build["status"], build["error"]["code"]) == ("followup", "failed", "stalled"), "GET build: followup, failed, stalled")
    await client.post(f"/api/v1/courses/{course_c}/build/retry")
    new = LAUNCH.queued.pop()
    requests_before = fake.total()
    check(await course_builder.run(*old) == "fenced", "the old run: fenced")
    check(fake.total() == requests_before and "round2" not in (await work_of(course_c))["questionnaire"], "it called no AI and wrote nothing")
    fake.answer(AIUseCase.COURSE_FOLLOWUP, s.followup_output("lin"))
    check(await course_builder.run(*new) == "answer_round2", "the new run: round 2")
    check(await course_builder.run(*new) == "fenced", "the same run delivered again after it ended: fenced")

    section(DOUBLE_DELIVERY)
    response = await client.post("/api/v1/courses", json={"text": "想学"})
    course_d = uuid.UUID(response.json()["courseId"])
    created.append(course_d)
    run = LAUNCH.queued.pop()
    fake.answer(AIUseCase.COURSE_INTAKE, s.all_slots_written(), s.all_slots_written())
    fake.answer(AIUseCase.COURSE_FOLLOWUP, s.followup_output("lin"), s.followup_output("zhou"))
    outcomes = sorted(await asyncio.gather(course_builder.run(*run), course_builder.run(*run)))
    check(outcomes.count("answer_round2") == 1 and set(outcomes) <= {"answer_round2", "stale", "fenced"}, f"one delivery writes, the other discards ({outcomes})")
    leftover = {k.value: len(v) for k, v in fake.answers.items() if v}
    fake.answers.clear()
    print(f"     unused scripted answers after the double delivery: {leftover}")
    return course_c


async def concurrency(client: AsyncClient, fake: FakeAI, created: list[uuid.UUID]) -> None:
    section("two pages submit round 1 at once")
    response = await client.post("/api/v1/courses", json={"text": LIN_WORDS})
    course_id = uuid.UUID(response.json()["courseId"])
    created.append(course_id)
    fake.answer(AIUseCase.COURSE_INTAKE, s.intake_output("lin"))
    await LAUNCH.drain()
    answers = [(f"r1-{i}", r["answer"]) for i, r in enumerate(s.rows("lin", "② 第一轮"), start=1)]
    responses = await asyncio.gather(
        client.put(round_url(str(course_id), 1), json=answers_body(answers, True)),
        client.put(round_url(str(course_id), 1), json=answers_body(answers, True)),
    )
    codes = sorted(r.status_code for r in responses)
    details = [r.json().get("detail") for r in responses if r.status_code == 409]
    check(codes == [202, 409] and details == ["round_already_submitted"], f"one 202, one 409 round_already_submitted ({codes})")
    check(len(LAUNCH.queued) == 1, "one run launched")
    LAUNCH.queued.clear()

    section("the same requestId twice at once")
    body = {"text": "想学化学", "requestId": f"twice-{uuid.uuid4().hex[:8]}"}
    responses = await asyncio.gather(client.post("/api/v1/courses", json=body), client.post("/api/v1/courses", json=body))
    ids = {r.json()["courseId"] for r in responses}
    created.extend(uuid.UUID(i) for i in ids)
    check([r.status_code for r in responses] == [202, 202] and len(ids) == 1, f"both 202, one course ({ids})")
    check(len(LAUNCH.queued) == 1, "one run launched")
    LAUNCH.queued.clear()

    section("deadline must be later than today")
    response = await client.post("/api/v1/courses", json={"text": "想学", "schedule": {"weekdays": [0], "period": "date", "endDate": "2000-01-01"}})
    check((response.status_code, response.json().get("detail")) == (422, "deadline_not_after_today"), "422 deadline_not_after_today")


async def schedule_lock_cases(
    client: AsyncClient,
    fake: FakeAI,
    user_id: uuid.UUID,
    created: list[uuid.UUID],
    course_b: uuid.UUID,
    course_c: uuid.UUID,
) -> None:
    section("saving the plan fails at start: no course either")
    before = await user_course_count(user_id)
    async with HeldScheduleLock(user_id):
        started = time.monotonic()
        response = await client.post("/api/v1/courses", json={"text": LIN_WORDS, "schedule": WORKDAYS_1M})
        waited = time.monotonic() - started
    check((response.status_code, response.json().get("detail")) == (409, "resource_busy"), f"409 resource_busy after {waited:.1f}s")
    check(await user_course_count(user_id) == before and not LAUNCH.queued, "no course, no run")

    section("confirming while the schedule is busy: nothing changes")
    await client.put(round_url(str(course_c), 2), json=answers_body([("r2-1", "先学前两章")], True))
    queue_map_and_syllabus(fake)
    check(await LAUNCH.drain() == ["review"], "course C reaches review")
    async with HeldScheduleLock(user_id):
        started = time.monotonic()
        response = await client.post(f"/api/v1/courses/{course_c}/build/confirm")
        waited = time.monotonic() - started
    check((response.status_code, response.json().get("detail")) == (409, "resource_busy"), f"confirm: 409 resource_busy after {waited:.1f}s")
    info = await course_info(user_id, course_c)
    build = (await client.get(f"/api/v1/courses/{course_c}/build")).json()
    check(info.confirmed_at is None and (build["step"], build["status"]) == ("review", "waiting_user"), "rolled back as a whole: not confirmed, still at review")
    check(await course_tasks(user_id, course_c) == 0, "no task")

    section("confirmed before this change, not placed: confirming again places it")
    async with AsyncSessionLocal() as db:
        await course_library.confirm_course(db, user_id=user_id, course_id=course_c)
    build = (await client.get(f"/api/v1/courses/{course_c}/build")).json()
    view = (await client.get(f"/api/v1/courses/{course_c}/schedule")).json()
    two_weekends = {"weekdays": [5, 6], "period": "2w", "endDate": ""}
    check(build["step"] == "done" and view["plan"] == two_weekends and view["lessons"] == [], "confirmed by the old code: done, a plan, no lessons")
    started = time.monotonic()
    responses = await asyncio.gather(
        client.post(f"/api/v1/courses/{course_c}/build/confirm"),
        client.post(f"/api/v1/courses/{course_c}/build/confirm"),
    )
    codes = sorted(r.status_code for r in responses)
    busy = [r.json().get("detail") for r in responses if r.status_code == 409]
    check(
        200 in codes and set(codes) <= {200, 409} and set(busy) <= {"resource_busy"},
        f"two pages confirm at once: {codes} ({time.monotonic() - started:.1f}s; a 409 is resource_busy on this slow link)",
    )
    check(await course_tasks(user_id, course_c) == 7, "placed once: 7 tasks")
    view = (await client.get(f"/api/v1/courses/{course_c}/schedule")).json()
    start = date.fromisoformat(view["periodStart"])
    check(
        [x["plannedDate"] for x in view["lessons"]] == await task_days(user_id, course_c)
        and view["periodEnd"] == (start + timedelta(days=13)).isoformat(),
        "GET schedule: the tasks' days; 2 周 = 14 days",
    )

    section("不排期: confirming is done at once")
    response = await client.post(f"/api/v1/courses/{course_b}/build/confirm")
    check(response.status_code == 200 and response.json()["step"] == "done", "confirm: 200, done")
    view = (await client.get(f"/api/v1/courses/{course_b}/schedule")).json()
    check(await course_tasks(user_id, course_b) == 0 and view == {"plan": None, "periodStart": None, "periodEnd": None, "lessons": []}, "no task, no plan")


async def fake_smoke(client: AsyncClient, user_id: uuid.UUID, created: list[uuid.UUID]) -> None:
    fake = FakeAI()
    fake.install()
    await xiao_lin(client, fake, user_id, created)
    course_b = await no_round1(client, fake, created)
    course_c = await failures(client, fake, user_id, created, course_b)
    await concurrency(client, fake, created)
    await schedule_lock_cases(client, fake, user_id, created, course_b, course_c)
    section("connections while a model answers")
    # Two runners of one run share this process during the double delivery:
    # one may be reading or writing while the other's model answers.
    single = [(sc, uc, n) for sc, uc, n in fake.pool_during_calls if sc != DOUBLE_DELIVERY]
    busy = [(sc, uc, n) for sc, uc, n in single if n]
    check(bool(single) and not busy, f"no pooled connection checked out while the model answered ({len(single)} requests; busy: {busy})")
    double = [n for sc, _uc, n in fake.pool_during_calls if sc == DOUBLE_DELIVERY]
    print(f"     during the double delivery (two runners at once): {double}")


# ---------- real models ----------


class Meter:
    """Times every builder call and counts its model requests (the RunUsage
    generate creates is captured; ai/ itself is untouched)."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.usages: list[Any] = []
        self.redo_logs: list[str] = []

    def install(self) -> None:
        original_usage = ai_client_module.RunUsage
        usages = self.usages
        redo_logs = self.redo_logs

        class Collect(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                redo_logs.append(record.getMessage())

        redo_logger = logging.getLogger("lemma.course_builder.ai_steps")
        redo_logger.setLevel(logging.INFO)
        redo_logger.addHandler(Collect())

        def make_usage(*args: Any, **kwargs: Any) -> Any:
            usage = original_usage(*args, **kwargs)
            usages.append(usage)
            return usage

        ai_client_module.RunUsage = make_usage  # type: ignore[assignment,misc]
        original = ai_client_module.AIClient.generate
        meter = self

        async def generate(client: Any, use_case: AIUseCase, prompt: str, output_type: Any, **kwargs: Any) -> Any:
            index = len(usages)
            logged = len(redo_logs)
            started = time.monotonic()
            pool = checked_out()
            record: dict[str, Any] = {"use_case": use_case.value, "pool_at_start": pool}
            try:
                output = await original(client, use_case, prompt, output_type, **kwargs)
            except Exception as error:
                record.update(outcome=f"error: {getattr(error, 'code', type(error).__name__)}", problems=getattr(error, "problems", None))
                raise
            else:
                record.update(outcome="ok", output=output.model_dump())
                return output
            finally:
                usage = usages[index] if len(usages) > index else None
                record.update(
                    seconds=round(time.monotonic() - started, 1),
                    requests=getattr(usage, "requests", None),
                    input_tokens=getattr(usage, "input_tokens", None),
                    output_tokens=getattr(usage, "output_tokens", None),
                    total_tokens=getattr(usage, "total_tokens", None),
                    redo_problems=[m.split("output failed the check: ", 1)[-1] for m in redo_logs[logged:]],
                )
                meter.calls.append(record)
                print(
                    f"{elapsed()}      call {record['use_case']}: {record['outcome']}, {record['seconds']}s, "
                    f"requests {record['requests']}, tokens {record['input_tokens']}+{record['output_tokens']}={record['total_tokens']}"
                )
                for problems in record["redo_problems"]:
                    print(f"{elapsed()}        redo because: {problems}")

        ai_client_module.AIClient.generate = generate  # type: ignore[assignment]


async def answer_first_options(client: AsyncClient, course_id: uuid.UUID, build: dict[str, Any]) -> dict[str, Any]:
    q = build["questionnaire"]
    answers = [(item["id"], item["options"][0]) for item in q["questions"]]
    response = await client.put(round_url(str(course_id), q["round"]), json=answers_body(answers, True))
    check(response.status_code == 202, f"submit round {q['round']} with first options: 202 ({response.status_code})")
    return response.json()


def backup_routes_only() -> None:
    """In this process only: the six 建课 use cases route to OpenRouter alone
    (defaults and .env unchanged)."""
    import ai.config as ai_config  # noqa: PLC0415 — smoke only

    routes = dict(ai_config.get_routes())
    for use_case in AIUseCase:
        if use_case.value.startswith("course_"):
            backup = [r for r in routes[use_case] if r.platform == "openrouter"]
            routes[use_case] = tuple(r.model_copy(update={"priority": 0}) for r in backup)
    ai_config.get_routes = lambda: routes  # type: ignore[assignment]


async def real_smoke(client: AsyncClient, user_id: uuid.UUID, created: list[uuid.UUID], *, backup_only: bool) -> None:
    from ai import init_ai_runtime, shutdown_ai_runtime  # noqa: PLC0415 — real models only
    from ai.config import routes_for  # noqa: PLC0415

    if backup_only:
        backup_routes_only()
    init_ai_runtime()
    meter = Meter()
    meter.install()
    for use_case in AIUseCase:
        if use_case.value.startswith("course_"):
            chain = " -> ".join(f"{r.platform}/{r.model} ({r.timeout_s}s)" for r in routes_for(use_case))
            print(f"     route {use_case.value}: {chain}")
    report_path = Path(f"/tmp/course_builder_real_ai{'_backup' if backup_only else ''}.json")
    report: dict[str, Any] = {"words": LIN_WORDS, "backup_only": backup_only}
    try:
        section("real models: 小林")
        response = await client.post("/api/v1/courses", json={"text": LIN_WORDS, "volume": "medium", "schedule": WORKDAYS_1M})
        check(response.status_code == 202, "POST /courses: 202")
        course_id = uuid.UUID(response.json()["courseId"])
        created.append(course_id)
        report["course_id"] = str(course_id)
        rounds: list[dict[str, Any]] = []
        for _ in range(6):
            outcomes = await LAUNCH.drain()
            build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
            print(f"     run ended: {outcomes} -> {build['step']} / {build['status']}")
            if build["status"] == "failed":
                report["failed"] = build
                check(False, f"real build failed at {build['step']}: {build['error']}")
                break
            if build["step"] in ("answer_round1", "answer_round2"):
                if "written_pairs" not in report:
                    report["written_pairs"] = (await work_of(course_id))["questionnaire"]["written"]
                if build["step"] == "answer_round2" and not rounds:
                    rounds.append({"round": 1, "questions": []})
                rounds.append(build["questionnaire"])
                await answer_first_options(client, course_id, build)
                continue
            break
        report["rounds"] = rounds
        info = await course_info(user_id, course_id)
        report["qa_pairs"] = [p.model_dump() for p in info.qa_pairs or []]
        async with AsyncSessionLocal() as db:
            km = await course_library.get_knowledge_map(db, user_id=user_id, course_id=course_id)
            syllabus = await course_library.get_syllabus(db, user_id=user_id, course_id=course_id)
        if km is not None and km.points:
            name_of = {p.id: p.name for p in km.points}
            report["knowledge_map"] = {
                "points": [p.name for p in km.points],
                "edges": [[name_of[e.before], name_of[e.after]] for e in km.edges],
            }
        if syllabus is not None and syllabus.chapters:
            report["syllabus"] = {
                "name": syllabus.name,
                "chapters": [
                    {
                        "name": c.name,
                        "units": [
                            {"name": u.name, "lessons": [{"title": l.title, "goal": l.goal, "points": [p.name for p in l.points]} for l in u.lessons]}
                            for u in c.units
                        ],
                    }
                    for c in syllabus.chapters
                ],
            }
        build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
        check(build["step"] == "review", f"the real build reaches review ({build['step']}, {build['status']})")
        if build["step"] == "review":
            response = await client.post(f"/api/v1/courses/{course_id}/build/confirm")
            check(response.status_code == 200 and response.json()["step"] == "done", f"confirm (with placing): done ({response.status_code})")
            check(await course_tasks(user_id, course_id) == info.counts.lessons, f"{info.counts.lessons} tasks in the schedule")
            view = (await client.get(f"/api/v1/courses/{course_id}/schedule")).json()
            report["schedule"] = view
            check(len(view["lessons"]) == info.counts.lessons, "GET schedule: every lesson has its day")
        async with AsyncSessionLocal() as db:
            ledger = (
                await db.execute(
                    select(AiUsageLog.use_case, AiUsageLog.success, AiUsageLog.latency_ms, AiUsageLog.total_tokens, AiUsageLog.route_model, AiUsageLog.actual_model, AiUsageLog.error_type)
                    .where(AiUsageLog.course_id == course_id)
                    .order_by(AiUsageLog.created_at)
                )
            ).all()
        report["ledger"] = [dict(row._mapping) for row in ledger]
        print(f"     ledger rows for the course: {len(ledger)}")
        for row in ledger:
            print(f"       {row.use_case}: success={row.success} {row.latency_ms}ms tokens={row.total_tokens} model={row.actual_model or row.route_model} {row.error_type or ''}")
        check(len(ledger) >= len([c for c in meter.calls if c["outcome"] == "ok"]), "every successful call has its ledger row")
        check(all(c["pool_at_start"] == 0 for c in meter.calls), "no pooled connection checked out when a call started")
        limits = {u.value: routes_for(u)[0].timeout_s for u in AIUseCase if u.value.startswith("course_")}
        slow = [c for c in meter.calls if c["seconds"] > limits[c["use_case"]]]
        check(not slow, f"every call answered within its route's timeout ({[(c['use_case'], c['seconds'], limits[c['use_case']]) for c in slow]})")
    finally:
        report["calls"] = meter.calls
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), "utf-8")
        print(f"     report written to {report_path}")
        await shutdown_ai_runtime()


# ---------- through a local Celery worker ----------


async def poll(client: AsyncClient, course_id: uuid.UUID, *, limit_s: float = 180) -> tuple[dict[str, Any], float]:
    started = time.monotonic()
    while True:
        build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
        if build["status"] != "running" or time.monotonic() - started > limit_s:
            return build, time.monotonic() - started
        await asyncio.sleep(2)


async def worker_smoke(client: AsyncClient, user_id: uuid.UUID, created: list[uuid.UUID]) -> None:
    section("through Redis and a local worker (real models)")
    response = await client.post("/api/v1/courses", json={"text": LIN_WORDS, "volume": "medium"})
    check(response.status_code == 202 and response.json()["status"] == "running", "POST /courses: 202, running")
    course_id = uuid.UUID(response.json()["courseId"])
    created.append(course_id)
    build, waited = await poll(client, course_id)
    print(f"     polled {waited:.1f}s -> {build['step']} / {build['status']}")
    check(build["status"] == "waiting_user" and build["step"] in ("answer_round1", "answer_round2"), "the worker ran intake: the page waits for the user")
    if build["step"] == "answer_round1":
        answers = [(q["id"], q["options"][0]) for q in build["questionnaire"]["questions"]]
        response = await client.put(round_url(str(course_id), 1), json=answers_body(answers, True))
        check(response.status_code == 202, "submit round 1: 202")
        build, waited = await poll(client, course_id)
        print(f"     polled {waited:.1f}s -> {build['step']} / {build['status']}")
        check(build["step"] == "answer_round2", "the worker ran the follow-up: round 2")
    async with AsyncSessionLocal() as db:
        rows = (await db.execute(select(AiUsageLog.use_case, AiUsageLog.success).where(AiUsageLog.course_id == course_id))).all()
    check(len(rows) >= 1 and all(r.success for r in rows), f"ledger rows written by the worker: {[r.use_case for r in rows]}")


# ---------- main ----------


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", required=True, type=uuid.UUID)
    parser.add_argument("--real-ai", action="store_true")
    parser.add_argument("--backup-only", action="store_true", help="with --real-ai: route the 建课 use cases to OpenRouter only")
    parser.add_argument("--via-worker", action="store_true", help="enqueue for a running local worker (real models)")
    args = parser.parse_args()
    args.real_ai = args.real_ai or args.backup_only
    # Show progress line by line even when piped (e.g. into tee).
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[union-attr]
    SECTIONS["total"] = 1 if (args.real_ai or args.via_worker) else FAKE_SECTIONS
    print(f"{elapsed()} smoke started ({'via worker' if args.via_worker else 'real models' if args.real_ai else 'fake AI'}, {SECTIONS['total']} sections)")
    user_id: uuid.UUID = args.user_id
    async with AsyncSessionLocal() as db:
        existing = (await db.execute(select(func.count()).select_from(ScheduleTask).where(ScheduleTask.user_id == user_id))).scalar_one()
    if existing:
        print("refusing: this user already has schedule tasks")
        return 2

    register_schedule_sources()
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=user_id, email=None)
    if not args.via_worker:
        app.dependency_overrides[get_launch] = lambda: LAUNCH
    created: list[uuid.UUID] = []
    started = time.monotonic()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://smoke", timeout=300) as client:
            if args.via_worker:
                await worker_smoke(client, user_id, created)
            elif args.real_ai:
                await real_smoke(client, user_id, created, backup_only=args.backup_only)
            else:
                await fake_smoke(client, user_id, created)
                app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=uuid.uuid4(), email=None)
                response = await client.get(f"/api/v1/courses/{created[0]}/build")
                check(response.status_code == 404, "someone else's build: 404")
    finally:
        app.dependency_overrides.clear()
        async with AsyncSessionLocal() as db:
            await db.execute(delete(ScheduleTask).where(ScheduleTask.user_id == user_id))
            await db.execute(delete(ScheduleOverdueRecord).where(ScheduleOverdueRecord.user_id == user_id))
            if created:
                await db.execute(delete(Course).where(Course.id.in_(created)))
            await db.commit()
            left = (await db.execute(select(func.count()).select_from(CourseBuild).where(CourseBuild.user_id == user_id))).scalar_one()
        print(f"\ncleanup: {len(created)} courses removed, course_builds left for the user: {left}")
        await engine.dispose()
    print(f"{time.monotonic() - started:.1f}s total")
    if FAILURES:
        print(f"SMOKE FAILED: {len(FAILURES)}")
        for label in FAILURES:
            print(f"  - {label}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
