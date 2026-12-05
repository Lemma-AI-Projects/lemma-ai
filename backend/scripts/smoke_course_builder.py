"""Course builder smoke on the real database, through the HTTP endpoints: a
课程生成模式 conversation (POST /api/v1/chat) settles the requirements and
hands over, then the build runs to review and ends with its closing turn
(the 系统通知 and the course chat's answer with the review questionnaire);
the user revises through the conversation and confirms by answering the
questionnaire, which places the course into the schedule. A run that died
without its closing turn is closed by polling the build.

Run (from backend/), with a profile that has no schedule tasks yet (the
script refuses otherwise):
    uv run python scripts/smoke_course_builder.py --user-id <profile uuid>
    uv run python scripts/smoke_course_builder.py --user-id <profile uuid> --real-ai
    uv run python scripts/smoke_course_builder.py --user-id <profile uuid> --via-worker
(--via-worker needs Redis and a worker running the current code:
 uv run celery -A tasks.celery_app worker)

Default: a scripted fake model (the framework's FunctionModel behind the real
ai_client, so the tool loop, checks, redos and errors run for real) plays
both the course chat and the two builder calls (the map, the syllabus),
answering from the sentence-to-schedule doc's samples; the usage ledger is
captured in memory. The chat fills the slot table with write_course_slots
and hands over with start_course_generation, which reads the table only.
Builds run inline: the endpoints' `launch` records (course_id, run_id) and
the script runs course_builder.run itself (with the real closing turn), so
it can check that no pooled connection is checked out while a builder model
is answering; closing-only runs are recorded and run the same way. A chat
request with no scripted step left fails like a broken model.

--real-ai: one complete course for Xiao Lin on the default models — the
course chat with a scripted user (the doc's answer where it is one of a
question's options, otherwise the first option), then the build and its
closing turn, one revision written in the questionnaire's 「其他」, then
confirming in the questionnaire — reporting every turn's and call's time,
the slot table, the qa pairs, knowledge map and syllabus (also written to
/tmp/course_builder_real_ai.json). --via-worker does the same through
Redis and a worker, polling the build as the page does.

Every course, conversation, schedule task and processing record it creates
is removed at the end; ledger rows of a real run are kept (real spend).
"""

import argparse
import asyncio
import json
import logging
import sys
import time
import uuid
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from sqlalchemy import delete, event, func, insert, select, text, update

import ai.client as ai_client_module
import ai.usage as ai_usage_module
from ai import AIUseCase
from api.v1.course_builds import get_launch, get_launch_close
from core.aio import drain_protected_writes
from core.database import AsyncSessionLocal, engine
from core.security import CurrentUser, get_current_user
from core.transaction import lock_in_transaction, transaction
from main import app
from models.ai_conversation import AiConversation, AiMessage
from models.ai_usage_log import AiUsageLog
from models.course import Course
from models.course_build import CourseBuild
from models.schedule_overdue_record import ScheduleOverdueRecord
from models.schedule_task import ScheduleTask
from schemas.ai import ChatRequest
from services import course_builder, course_library, questionnaire_service
from services import course_conversation_service as ccs
from services.chat_service import TurnContext, prepare_turn, stream_turn
from services.course_conversation_service import SlotState, submitted_questions
from services.schedule_sources import register_schedule_sources
from tests.course_builder import samples as s

FAILURES: list[str] = []
STATEMENTS = 0
LIN_WORDS = s.samples()["questionnaires"]["lin"]["words"]
ZHOU_WORDS = s.samples()["questionnaires"]["zhou"]["words"]
WORKDAYS_1M = {"weekdays": [0, 1, 2, 3, 4], "period": "1m", "endDate": ""}
TWO_WEEKENDS = {"weekdays": [5, 6], "period": "2w", "endDate": ""}
CHAT_USE_CASES = {AIUseCase.COURSE_CHAT, AIUseCase.TEXT_CHAT}

SCENARIO = [""]
DOUBLE_DELIVERY = "the same run delivered twice at once"
# Its builder calls run while a chat request is open, which may hold a connection of its own.
INTERLEAVED = "typed while the course is being built, the run's closing lands before the turn ends: the turn sends the questionnaire anew"
STARTED = time.monotonic()
SECTIONS = {"done": 0, "total": 0}
FAKE_SECTIONS = 44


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
            outcomes.append(await course_builder.run(course_id, run_id, close=ccs.close_turn))
            print(f"{elapsed()}      run ended: {outcomes[-1]}")
        return outcomes


class CloseLauncher:
    """The closing-only task: recorded, then run inline."""

    def __init__(self) -> None:
        self.queued: list[tuple[uuid.UUID, uuid.UUID, str | None]] = []

    def __call__(self, course_id: uuid.UUID, run_id: uuid.UUID, code: str | None) -> None:
        self.queued.append((course_id, run_id, code))

    async def drain(self) -> list[str]:
        outcomes = []
        while self.queued:
            course_id, run_id, code = self.queued.pop(0)
            outcomes.append(await course_builder.close_run(course_id, run_id, code=code, close=ccs.close_turn))
            print(f"{elapsed()}      closing-only run ended: {outcomes[-1]} (code {code})")
        return outcomes


LAUNCH = Launcher()
LAUNCH_CLOSE = CloseLauncher()


# ---------- the scripted model ----------


def ask(*questions: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    return ("ask_questionnaire", {"questions": list(questions)})


def write(args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    return ("write_course_slots", args)


START = ("start_course_generation", {})
OUTLINE = ("read_course_outline", {})
DECIDE = ("ask_course_decision", {})
REVISE = ("revise_course", {})
BROKEN = ModelHTTPError(status_code=503, model_name="fake", body="unavailable (smoke)")


def _last_prompt_at(messages: list[ModelMessage]) -> int:
    """Index of the message carrying this turn's user prompt."""
    return max(
        index
        for index, message in enumerate(messages)
        if isinstance(message, ModelRequest) and any(isinstance(p, UserPromptPart) for p in message.parts)
    )


class FakeAI:
    """Builder calls answer from per-use-case queues; chat requests (the
    course chat and ordinary chat, closing turns included) answer from one
    queue of steps — text pieces stream first, then tool calls; a step that
    is an exception is raised, and with no step left a request fails like a
    broken model."""

    def __init__(self) -> None:
        self.answers: dict[AIUseCase, list[Any]] = defaultdict(list)
        self.chat: list[Any] = []
        self.chat_seen: list[tuple[AIUseCase, list[ModelMessage], AgentInfo]] = []
        self.requests: dict[AIUseCase, int] = defaultdict(int)
        self.pool_during_calls: list[tuple[str, str, int]] = []
        self.ledger: list[dict[str, Any]] = []
        # Run at the start of the next chat request (then dropped).
        self.at_next_chat: list[Any] = []

    def install(self) -> None:
        async def persist(record: dict[str, Any], **ids: Any) -> None:
            self.ledger.append({**record, **ids})

        ai_usage_module._persist = persist  # type: ignore[assignment]
        ai_client_module.resolve = self.model_for  # type: ignore[assignment]

    def answer(self, use_case: AIUseCase, *answers: Any) -> None:
        self.answers[use_case].extend(answers)

    def say(self, *steps: Any) -> int:
        """Queue chat steps; returns the chat request count before them."""
        self.chat.extend(steps)
        return len(self.chat_seen)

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

        async def stream(messages: list[ModelMessage], info: AgentInfo):  # noqa: ANN202
            self.chat_seen.append((use_case, list(messages), info))
            self.requests[use_case] += 1
            while self.at_next_chat:
                await self.at_next_chat.pop(0)()
            step = self.chat.pop(0) if self.chat else BROKEN
            if isinstance(step, BaseException):
                raise step
            for item in step:
                if isinstance(item, str):
                    yield item
            calls = [item for item in step if isinstance(item, tuple)]
            for index, (name, args) in enumerate(calls):
                yield {index: DeltaToolCall(name=name, json_args=json.dumps(args, ensure_ascii=False), tool_call_id=f"c{len(self.chat_seen)}-{index}")}

        return FunctionModel(function=respond, stream_function=stream)

    def last_chat(self) -> tuple[AIUseCase, list[ModelMessage], AgentInfo]:
        return self.chat_seen[-1]

    def tool_names(self, index: int = -1) -> set[str]:
        return {tool.name for tool in self.chat_seen[index][2].function_tools}

    def instructions(self, index: int = -1) -> str:
        return self.chat_seen[index][2].instructions or ""

    def tool_returns(self, since: int) -> list[dict[str, Any]]:
        """What the tools handed back to the model during the turn whose
        requests start at `since`: the returns after the turn's user prompt
        in its last request (earlier turns' returns, replayed, sit before it)."""
        requests = self.chat_seen[since:]
        if not requests:
            return []
        _use_case, messages, _info = requests[-1]
        return [
            p.content
            for message in messages[_last_prompt_at(messages) + 1 :]
            if isinstance(message, ModelRequest)
            for p in message.parts
            if isinstance(p, ToolReturnPart) and isinstance(p.content, dict)
        ]

    def replayed(self, index: int = -1) -> list[tuple[str, Any, dict[str, Any]]]:
        """(tool, arguments, return) of the earlier turns' calls in the
        history a request was sent, oldest first."""
        _use_case, messages, _info = self.chat_seen[index]
        before = messages[: _last_prompt_at(messages) + 1]
        calls = {p.tool_call_id: p for m in before if isinstance(m, ModelResponse) for p in m.parts if isinstance(p, ToolCallPart)}
        returns = [p for m in before if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, ToolReturnPart)]
        return [(r.tool_name, calls[r.tool_call_id].args, r.content) for r in returns if r.tool_call_id in calls]

    def total(self) -> int:
        return sum(self.requests.values())

    def prompt(self, index: int) -> str:
        """The text in the user's place of a request's turn."""
        _use_case, messages, _info = self.chat_seen[index]
        message = messages[_last_prompt_at(messages)]
        return next(str(p.content) for p in message.parts if isinstance(p, UserPromptPart))


def queue_map_and_syllabus(fake: FakeAI) -> None:
    """Draw (a draft that fails the structure check, then a map that
    passes), syllabus (a draft that fails, then the doc's)."""
    fake.answer(AIUseCase.COURSE_MAP_DRAW, s.draw_output("draft"), s.draw_output("checked"))
    fake.answer(AIUseCase.COURSE_SYLLABUS, s.syllabus_output("syllabus_draft"), s.syllabus_output())


# ---------- the chat over HTTP ----------


class Chat:
    """One conversation through POST /api/v1/chat."""

    def __init__(self, client: AsyncClient, created_conversations: list[uuid.UUID]) -> None:
        self.client = client
        self.created = created_conversations
        self.id: uuid.UUID | None = None
        self.last: list[tuple[str, dict[str, Any]]] = []  # the last 200 response's events

    async def send(self, body: dict[str, Any]) -> tuple[int, list[tuple[str, dict[str, Any]]], Any]:
        if self.id is not None:
            body = {"conversationId": str(self.id), **body}
        response = await self.client.post("/api/v1/chat", json=body)
        await drain_protected_writes()
        if response.status_code != 200:
            return response.status_code, [], response.json()
        if self.id is None:
            self.id = uuid.UUID(response.headers["X-Conversation-Id"])
            self.created.append(self.id)
        self.last = frames(response.text)
        return 200, self.last, None

    async def type(self, content: str, **extra: Any) -> tuple[int, list[tuple[str, dict[str, Any]]], Any]:
        return await self.send({"messages": [{"role": "user", "content": content}], **extra})

    async def answer(self, card: dict[str, Any], values: list[str]) -> tuple[int, list[tuple[str, dict[str, Any]]], Any]:
        answers = {q["id"]: [v] for q, v in zip(card["questions"], values, strict=True)}
        return await self.send({"questionnaireAnswer": {"questionnaireId": card["questionnaireId"], "answers": answers}})


def frames(body: str) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for block in body.split("\n\n"):
        lines = block.strip().splitlines()
        if lines:
            out.append((lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: "))))
    return out


def events(stream: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [event for event, _ in stream]


def card_of(stream: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    return next((data for event, data in stream if event == "tool"), {})


async def typed_turn(user_id: uuid.UUID, conversation_id: uuid.UUID, content: str) -> TurnContext:
    """prepare_turn for a typed message, without running the turn: what the
    turn read from the database is fixed at this moment."""
    async with AsyncSessionLocal() as db:
        context = await prepare_turn(
            db,
            ChatRequest.model_validate({"conversationId": str(conversation_id), "messages": [{"role": "user", "content": content}]}),
            CurrentUser(id=user_id, email=None),
            LAUNCH,
        )
    assert context is not None
    return context


async def finish(context: TurnContext) -> None:
    async for _chunk in stream_turn(context):
        pass
    await drain_protected_writes()


# ---------- database helpers ----------


async def work_of(course_id: uuid.UUID) -> dict[str, Any]:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(CourseBuild.work_json).where(CourseBuild.course_id == course_id))).scalar_one()


async def build_row(course_id: uuid.UUID) -> Any:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(CourseBuild.conversation_id, CourseBuild.run_status).where(CourseBuild.course_id == course_id))).one()


async def course_info(user_id: uuid.UUID, course_id: uuid.UUID) -> course_library.CourseInfo:
    async with AsyncSessionLocal() as db:
        info = await course_library.get_course(db, user_id=user_id, course_id=course_id)
    assert info is not None
    return info


async def pairs_of(user_id: uuid.UUID, course_id: uuid.UUID) -> list[tuple[str, str]]:
    info = await course_info(user_id, course_id)
    return [(pair.question, pair.answer) for pair in info.qa_pairs or []]


async def slot_table(conversation_id: uuid.UUID) -> dict[str, Any] | None:
    """The slot table as the conversation row holds it."""
    async with AsyncSessionLocal() as db:
        return (
            await db.execute(select(AiConversation.course_requirements_json).where(AiConversation.id == conversation_id))
        ).scalar_one()


async def course_tasks(user_id: uuid.UUID, course_id: uuid.UUID) -> int:
    async with AsyncSessionLocal() as db:
        return (
            await db.execute(
                select(func.count())
                .select_from(ScheduleTask)
                .where(ScheduleTask.user_id == user_id, ScheduleTask.source_kind == "course", ScheduleTask.source_id == str(course_id))
            )
        ).scalar_one()


async def task_days(user_id: uuid.UUID, course_id: uuid.UUID) -> list[str]:
    async with AsyncSessionLocal() as db:
        days = (
            await db.execute(
                select(ScheduleTask.planned_date)
                .where(ScheduleTask.user_id == user_id, ScheduleTask.source_kind == "course", ScheduleTask.source_id == str(course_id))
                .order_by(ScheduleTask.sequence)
            )
        ).scalars()
        return [day.isoformat() for day in days]


async def user_course_count(user_id: uuid.UUID) -> int:
    async with AsyncSessionLocal() as db:
        return (await db.execute(select(func.count()).select_from(Course).where(Course.user_id == user_id))).scalar_one()


async def conversation_course(user_id: uuid.UUID, conversation_id: uuid.UUID) -> uuid.UUID | None:
    async with AsyncSessionLocal() as db:
        return await course_builder.find_conversation_course(db, user_id=user_id, conversation_id=conversation_id)


async def last_assistant(conversation_id: uuid.UUID) -> AiMessage:
    async with AsyncSessionLocal() as db:
        return (
            await db.execute(
                select(AiMessage)
                .where(AiMessage.conversation_id == conversation_id, AiMessage.role == "assistant")
                .order_by(AiMessage.created_at.desc())
                .limit(1)
            )
        ).scalar_one()


async def messages_of(conversation_id: uuid.UUID) -> list[AiMessage]:
    async with AsyncSessionLocal() as db:
        return list(
            (await db.execute(select(AiMessage).where(AiMessage.conversation_id == conversation_id).order_by(AiMessage.created_at))).scalars()
        )


async def last_card(conversation_id: uuid.UUID) -> dict[str, Any]:
    """The questionnaire on the conversation's last assistant message."""
    message = await last_assistant(conversation_id)
    return message.tool_json or {}


async def build_record(course_id: uuid.UUID) -> Any:
    async with AsyncSessionLocal() as db:
        return (
            await db.execute(
                select(
                    CourseBuild.run_status,
                    CourseBuild.run_id,
                    CourseBuild.closed_run_id,
                    CourseBuild.revisions_json,
                    CourseBuild.error_code,
                ).where(CourseBuild.course_id == course_id)
            )
        ).one()


async def expire_lease(course_id: uuid.UUID) -> None:
    async with AsyncSessionLocal() as db:
        await db.execute(update(CourseBuild).where(CourseBuild.course_id == course_id).values(lease_until=func.now() - text("interval '1 second'")))
        await db.commit()


async def build_of(client: AsyncClient, course_id: uuid.UUID) -> dict[str, Any]:
    return (await client.get(f"/api/v1/courses/{course_id}/build")).json()


def runs_of(build: dict[str, Any]) -> list[tuple[str, str]]:
    """(kind, result) of every run, oldest first."""
    return [(run["kind"], run["result"]) for run in build["runs"]]


def versions_of(build: dict[str, Any]) -> list[str | None]:
    """Where the version each run produced stands (None: the run left none)."""
    return [run["version"] for run in build["runs"]]


async def schedule_of(client: AsyncClient, course_id: uuid.UUID) -> dict[str, Any]:
    return (await client.get(f"/api/v1/courses/{course_id}/schedule")).json()


def days_of(view: dict[str, Any]) -> list[tuple[str, str]]:
    """(lesson id, day) of every lesson of a schedule view."""
    return [(lesson["lessonId"], lesson["plannedDate"]) for lesson in view["lessons"]]


async def course_events(client: AsyncClient, conversation_id: uuid.UUID) -> list[tuple[str, str | None]]:
    """(event, where its run's version stands) of the conversation's 系统通知, as GET messages gives them."""
    listed = (await client.get(f"/api/v1/conversations/{conversation_id}/messages")).json()
    return [(m["tool"]["event"], (m["tool"]["run"] or {}).get("version")) for m in listed if m["tool"] and m["tool"]["type"] == "course_event"]


async def course_cards(client: AsyncClient, conversation_id: uuid.UUID) -> list[dict[str, Any]]:
    """The conversation's course cards as GET messages gives them, in order."""
    listed = (await client.get(f"/api/v1/conversations/{conversation_id}/messages")).json()
    return [m["tool"] for m in listed if m["tool"] and m["tool"]["type"] == "course_build"]


def is_run_card(card: dict[str, Any], course_id: uuid.UUID, build: dict[str, Any], kind: str) -> bool:
    """A course card for the build's current run, of this kind, as it is sent."""
    return card == {"type": "course_build", "courseId": str(course_id), "runId": build["runId"], "kind": kind} and build["kind"] == kind


def chat_for(client: AsyncClient, conversations: list[uuid.UUID], conversation_id: uuid.UUID) -> "Chat":
    chat = Chat(client, conversations)
    chat.id = conversation_id
    return chat


def closing(said: str = "课程好了，请过目。") -> list[Any]:
    """A closing turn that says something and sends the decision questionnaire."""
    return [said, DECIDE]


def kind_of(message: AiMessage) -> str | None:
    """The decision questionnaire a message sent, from its tool record."""
    calls = (message.tool_log_json or {}).get("calls", [])
    return next((c["result"].get("kind") for c in calls if c["tool"] == "ask_course_decision"), None)


def revised_output(**changes: Any) -> dict[str, Any]:
    """按意见修改's answer on the doc's version: the map left alone, the
    syllabus (with `changes` applied by the caller) and nothing unmet."""
    return {"map": {"points": [], "edges": []}, "syllabus": s.syllabus_output().model_dump(), "unmet": [], **changes}


def merged_lessons() -> dict[str, Any]:
    """速度与时间 and 位移与时间 merged into one lesson."""
    syllabus = s.syllabus_output().model_dump()
    unit = next(u for c in syllabus["chapters"] for u in c["units"] if len(u["lessons"]) == 2)
    first, second = unit["lessons"]
    unit["lessons"] = [{"title": "速度、位移与时间", "goal": f"{first['goal']}；{second['goal']}", "points": first["points"] + second["points"]}]
    return revised_output(syllabus=syllabus)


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


def round1(who: str) -> tuple[str, dict[str, Any]]:
    return ask(*s.questionnaire(who, "② 第一轮"))


def doc_pairs(who: str, step: str) -> list[tuple[str, str]]:
    return [(row["question"], row["answer"]) for row in s.rows(who, step)]


def by_slot(who: str) -> dict[str, tuple[str, str]]:
    """Slot -> the (question, answer) the doc hands over for it."""
    return {row["slot"]: (row["question"], row["answer"]) for row in s.samples()["questionnaires"][who]["rows"] if row["slot"]}


async def asked_and_answered(chat: Chat, fake: FakeAI, who: str, words: str, course_build: dict[str, Any]) -> None:
    """Two turns every later scenario starts from: the stated slots written
    and the first round asked, then the answer taken without writing anything."""
    fake.say([write(s.stated(who))], ["问几件事。", round1(who)])
    _, stream, _ = await chat.type(words, courseBuild=course_build)
    fake.say(["收到，想好了告诉我。"])
    await chat.answer(card_of(stream), s.answers(who, "② 第一轮"))


# ---------- fake-AI scenarios ----------


async def xiao_lin(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> uuid.UUID:
    section("小林: the first turn writes what he said into the slot table, then asks the rest; no course")
    chat = Chat(client, conversations)
    before_courses = await user_course_count(user_id)
    said = "开学前预习必修一，目标很清楚。还有三件事要问清，课程才排得准。"
    since = fake.say([write(s.stated("lin"))], [said, round1("lin")])
    status, stream, _ = await chat.type(LIN_WORDS, courseBuild={"volume": "medium", "schedule": WORKDAYS_1M})
    assert chat.id is not None
    check(status == 200 and events(stream) == ["delta", "tool", "usage", "done"], f"turn 1: {status} {events(stream)}")
    first_card = card_of(stream)
    check(all(set(q) == {"id", "title", "options", "multiple"} for q in first_card["questions"]), "the questionnaire is the generic one: no slot on its questions")
    use_case, _messages, _info = fake.chat_seen[since]
    instructions = fake.instructions(since)
    check(use_case == AIUseCase.COURSE_CHAT, "the turn ran as the course chat")
    check("课程生成模式" in instructions and s.samples()["settings"]["lin"]["lines"] in instructions, "the SOP with the course settings")
    check("还没有交接" in instructions, "progress: not handed over")
    check("还空着：主题、范围、目的、深度、起点、讲解风格" in instructions, "the SOP shows the slot table: all six empty")
    check({"ask_questionnaire", "write_course_slots", "start_course_generation"} <= fake.tool_names(since) and "read_course_outline" not in fake.tool_names(since), f"tools: {sorted(fake.tool_names(since))}")
    wrote = fake.tool_returns(since)
    check(
        len(wrote) == 1 and wrote[0]["status"] == "ok" and wrote[0]["missing"] == ["深度", "起点", "讲解风格"] and "主题：高中物理（用户自己说的）" in wrote[0]["table"],
        "write_course_slots returned the whole table and what is still empty",
    )
    table = await slot_table(chat.id)
    check(
        table is not None
        and {k: v for k, v in table.items() if k.startswith("slot:")} == {"slot:主题": {"answer": "高中物理"}, "slot:范围": {"answer": "必修第一册"}, "slot:目的": {"answer": "预习新课"}}
        and table["extra:学习期限"]["answer"] == "开学前",
        f"the first turn's slots are written with the conversation row ({sorted(table or {})})",
    )
    message = await last_assistant(chat.id)
    log = message.tool_log_json or {}
    check(
        [(c["tool"], c["step"], c["at"]) for c in log.get("calls", [])] == [("write_course_slots", 1, 0), ("ask_questionnaire", 2, len(said))]
        and "table" not in log["calls"][0]["result"],
        "the tool record: the write alone in step 1, the sentence and the questionnaire in step 2; no table kept",
    )
    async with AsyncSessionLocal() as db:
        settings_json = (await db.execute(select(AiConversation.course_settings_json).where(AiConversation.id == chat.id))).scalar_one()
    check(settings_json == {"volume": "medium", "schedule": {"weekdays": [0, 1, 2, 3, 4], "period": "1m", "end_date": ""}}, f"course settings kept on the conversation ({settings_json})")
    check(await user_course_count(user_id) == before_courses and await conversation_course(user_id, chat.id) is None, "no course yet")
    check(fake.ledger[-1]["use_case"] == "course_chat" and fake.ledger[-1]["conversation_id"] == str(chat.id), "ledger: course_chat with the conversation id")

    section("小林: the answer is put into slots by 题号 in the turn that submits it; a follow-up questionnaire")
    two_slots = {"slots": [{"slot": "深度", "from_question": "1.1"}, {"slot": "起点", "from_question": "1.2"}]}
    since = fake.say([write(two_slots)], ["收到。必修一一共四章，再确认一下范围。", ask(*s.questionnaire("lin", "④ 第二轮"))])
    status, stream, _ = await chat.answer(first_card, s.answers("lin", "② 第一轮"))
    second_card = card_of(stream)
    check(status == 200 and second_card.get("type") == "questionnaire", "answering round 1: a follow-up questionnaire")
    instructions = fake.instructions(since)
    check(
        "主题：高中物理（用户自己说的）" in instructions and "  1.1 学到什么程度算够？ → 会做课本上的常规题" in instructions and "还空着：深度、起点、讲解风格" in instructions,
        "the table in the SOP: last turn's slots, and this turn's answers listed under their 题号 before they are stored",
    )
    replayed = fake.replayed(since)
    check(
        [r[0] for r in replayed] == ["write_course_slots", "ask_questionnaire"]
        and replayed[0][1] == s.stated("lin")
        and replayed[0][2] == {"status": "ok", "missing": ["深度", "起点", "讲解风格"]}
        and replayed[1][2]["now"].startswith("用户已交"),
        "last turn's calls are replayed: arguments as given, the write's return without the table, the questionnaire answered",
    )
    wrote = fake.tool_returns(since)
    check(wrote[0]["missing"] == ["讲解风格"] and "深度：学到什么程度算够？ → 会做课本上的常规题（问卷 1.1）" in wrote[0]["table"], "the write by 题号: the question and the answer are the user's submitted words")
    table = await slot_table(chat.id) or {}
    qid = first_card["questionnaireId"]
    check(
        table.get("slot:深度") == {"from": f"{qid}:q1"} and table.get("slot:起点") == {"from": f"{qid}:q2"} and table.get(f"used:{qid}:q1") is True and table.get("slot:主题") == {"answer": "高中物理"},
        "the row: the two slots hold references to the questions, merged onto last turn's table",
    )

    section("小林: the hand-over is refused one slot short, the slot is filled, then it passes")
    last_slot = {"slots": [{"slot": "讲解风格", "from_question": "1.3"}]}
    since = fake.say([START], [write(last_slot)], [START], ["需求齐了，课程开始生成了，大概一两分钟，好了我来告诉你。"])
    status, stream, _ = await chat.answer(second_card, s.answers("lin", "④ 第二轮"))
    returns = fake.tool_returns(since)
    check(
        [r["status"] for r in returns] == ["rejected", "ok", "started"] and returns[0]["missing"] == ["讲解风格"] and "还空着：讲解风格" in returns[0]["table"],
        f"rejected (讲解风格 empty, with the table), filled, started ({[r.get('status') for r in returns]})",
    )
    check(events(stream) == ["tool", "delta", "usage", "done"], f"the card first, then the text: {events(stream)}")
    card = card_of(stream)
    course_id = uuid.UUID(card["courseId"])
    created.append(course_id)
    first_build = await build_of(client, course_id)
    check(is_run_card(card, course_id, first_build, "build"), f"the course card: this course, the run just started, kind build ({card})")
    check(runs_of(first_build) == [("build", "running")] and first_build["runs"][0]["runId"] == card["runId"], f"GET build: one run, running ({first_build['runs']})")
    check(len(LAUNCH.queued) == 1, "one run launched after the commit")
    info = await course_info(user_id, course_id)
    check(info.original_request == LIN_WORDS and info.volume == "medium", "the course: 原话 and volume")
    pairs = await pairs_of(user_id, course_id)
    slots = by_slot("lin")
    expected = [slots[slot] for slot in course_builder.SLOTS] + [("学习期限", "开学前")] + doc_pairs("lin", "④ 第二轮")
    check(pairs == expected, f"8 qa pairs: the six slots in slot order (asked ones in the user's submitted words), the extra, then the follow-up answer nobody put into a slot ({len(pairs)})")
    doc_need = s.samples()["questionnaires"]["lin"]["need_text"]
    check(sorted(s.need_text(info.original_request, info.qa_pairs or []).splitlines()) == sorted(doc_need.splitlines()), "the same pairs as the doc's 课程需求 (the extra moved behind the slots)")
    row = await build_row(course_id)
    check(row.conversation_id == chat.id and row.run_status == "running", "build record: running, linked to the conversation")
    view = (await client.get(f"/api/v1/courses/{course_id}/schedule")).json()
    check(view == {"plan": WORKDAYS_1M, "placement": "none", "periodStart": None, "periodEnd": None, "lessons": []}, "the schedule plan as the home page sent it; no syllabus yet, so no dates")
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    check((build["step"], build["status"], build["conversationId"]) == ("draw_map", "running", str(chat.id)), f"GET build: draw_map, running ({build['step']}, {build['status']})")
    listed = await client.get(f"/api/v1/conversations/{chat.id}/messages")
    tools = [m["tool"] for m in listed.json() if m["tool"]]
    check([t["type"] for t in tools] == ["questionnaire", "questionnaire_answer", "questionnaire", "questionnaire_answer", "course_build"], f"history tools: {[t['type'] for t in tools]}")

    section("小林: after the hand-over the table is closed and asking's tools are gone; the refusal is in the history")
    since = fake.say(["课程已经在生成了，看卡片上的进度。"])
    status, stream, _ = await chat.type("再开始一次")
    instructions = fake.instructions(since)
    check("现在在「画知识地图」这一步" in instructions and "【现在：系统正在生成或修改课程】" in instructions, "the SOP: the building part, with the progress")
    check("【六项】" not in instructions and "【现在：课程生成好了" not in instructions, "no other stage's part")
    check("讲解风格：你喜欢老师怎么讲？ → 多举生活里的例子（问卷 1.3）" in instructions and "还空着：（无）" in instructions, "the table is still shown, complete")
    gone = {"write_course_slots", "start_course_generation", "ask_questionnaire", "ask_course_decision", "revise_course"} & fake.tool_names(since)
    check(not gone, f"no slot table, generic questionnaire, hand-over or decision tool while building ({sorted(gone)})")
    starts = [r[2] for r in fake.replayed(since) if r[0] == "start_course_generation"]
    check(
        [r["status"] for r in starts] == ["rejected", "started"] and starts[0]["missing"] == ["讲解风格"] and "table" not in starts[0],
        "the refused hand-over is in the replayed history: what was missing, without the table",
    )
    check(status == 200 and not card_of(stream) and len(LAUNCH.queued) == 1, "no card, nothing more launched")

    section("小林: the build runs to review, then its closing turn; the run ends with it")
    queue_map_and_syllabus(fake)
    during: list[course_builder.BuildView] = []

    async def build_now() -> None:
        async with AsyncSessionLocal() as db:
            during.append(await course_builder.get_build(db, user_id=user_id, course_id=course_id))

    fake.at_next_chat.append(build_now)
    said = "课程生成好了：3 章、7 节课。先补数学工具，再讲运动的描述和匀变速。请你过目。"
    since = fake.say(closing(said))
    before = dict(fake.requests)
    check(await LAUNCH.drain() == ["review"], "the run goes from the map straight to the syllabus, then review")
    calls = {k.value: fake.requests[k] - before.get(k, 0) for k in fake.requests if fake.requests[k] - before.get(k, 0)}
    check(calls == {"course_map_draw": 2, "course_syllabus": 2, "course_chat": 1}, f"requests: draw 2 (one redo), syllabus 2 (one redo), the closing turn 1 ({calls})")
    check(bool(during) and (during[0].step, during[0].status) == ("review", "running"), f"while the closing turn runs the build shows review, running ({[(v.step, v.status) for v in during]})")
    info = await course_info(user_id, course_id)
    check((info.counts.points, info.counts.edges, info.counts.lessons) == (16, 16, 7), f"16 points, 16 edges, 7 lessons ({info.counts})")
    check(await work_of(course_id) == {}, "work_json is not used")
    rows = [r for r in fake.ledger if r["course_id"] == str(course_id)]
    check([r["use_case"] for r in rows] == ["course_map_draw", "course_syllabus"], "one ledger row per builder call, each with the course id")
    system, answer = (await messages_of(chat.id))[-2:]
    check(
        system.role == "system"
        and system.tool_json == {"type": "course_event", "courseId": str(course_id), "event": "ready", "runId": first_build["runId"]}
        and system.content_text.startswith("【系统通知】")
        and "    第 7 课「自由落体」" in system.content_text,
        "the 系统通知: ready, with every lesson's title",
    )
    check(
        answer.role == "assistant" and answer.content_text == said and kind_of(answer) == "review"
        and (answer.tool_json or {}).get("questions", [{}])[0].get("options") == ["确认，就按这一版", "先不确认，我再看看"],
        "the closing answer with the program's review questionnaire",
    )
    record = await build_record(course_id)
    check(record.run_status == "idle" and record.closed_run_id is not None, "the run ended, its closing written")
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    check((build["step"], build["status"]) == ("review", "waiting_user") and not LAUNCH_CLOSE.queued, "GET build: review, waiting_user; nothing owed")
    check(versions_of(build) == ["awaiting_confirmation"] and await course_events(client, chat.id) == [("ready", "awaiting_confirmation")], "the version this run produced awaits confirmation, in GET build and on its 系统通知 in GET messages")
    previewed = await schedule_of(client, course_id)
    preview_days = [date.fromisoformat(day) for _, day in days_of(previewed)]
    check(
        previewed["placement"] == "preview" and len(preview_days) == 7 and all(x["status"] == "todo" for x in previewed["lessons"]) and [x["number"] for x in previewed["lessons"]] == list(range(1, 8)),
        f"GET schedule before confirming: a preview, a day for each of the 7 lessons ({[day.isoformat() for day in preview_days]})",
    )
    preview_start = date.fromisoformat(previewed["periodStart"])
    check(
        previewed["periodEnd"] == (preview_start + timedelta(days=29)).isoformat() and preview_days == sorted(preview_days) and all(day >= preview_start and day.weekday() < 5 for day in preview_days),
        "the previewed period starts today and lasts 1 个月; the days are study weekdays in lesson order",
    )
    check(await course_tasks(user_id, course_id) == 0 and await schedule_of(client, course_id) == previewed, "nothing was written: no task, and asking again gives the same")
    instructions = fake.instructions(since)
    check("【现在：课程生成好了，等用户过目】" in instructions and "还没有改过，最多可以改 5 次" in instructions, "the closing turn: the review part of the SOP, the progress")
    check(fake.prompt(since) == system.content_text, "the 系统通知 is the closing turn's message in the user's place")
    check({"ask_course_decision", "read_course_outline"} <= fake.tool_names(since) and "revise_course" not in fake.tool_names(since), "the closing turn's tools")
    listed = (await client.get(f"/api/v1/conversations/{chat.id}/messages")).json()
    check([m["role"] for m in listed[-2:]] == ["system", "assistant"] and listed[-1]["tool"]["status"] == "open", "GET messages: the system message, then the open questionnaire")

    section("小林: typed at review: a question is answered from the outline, the program sends the questionnaire the turn left out")
    since = fake.say([OUTLINE], ["一共 7 节课。"])
    status, stream, _ = await chat.type("课程里都有什么？")
    check("read_course_outline" in fake.tool_names(since) and "revise_course" in fake.tool_names(since), "typed at review: the outline and revise_course are there")
    outline = next(r for r in fake.tool_returns(since) if r.get("status") == "ok")
    check(outline["name"] == s.samples()["syllabus"]["name"] and sum(len(u["lessons"]) for c in outline["chapters"] for u in c["units"]) == 7, "the outline is the stored syllabus")
    check(events(stream)[-2:] == ["tool", "done"] and card_of(stream)["questions"][0]["options"][0] == "确认，就按这一版", f"the program's review questionnaire, before done ({events(stream)})")
    message = await last_assistant(chat.id)
    check(kind_of(message) == "review" and message.tool_log_json["calls"][-1]["tool"] == "ask_course_decision", "kept in the tool record as the questionnaire's call")
    check(not LAUNCH.queued, "no revision started")

    section("小林: typing 「可以，确认吧」 confirms nothing; the questionnaire is sent again")
    since = fake.say(["要在问卷里点「确认，就按这一版」才算，我再发一份。", DECIDE])
    status, stream, _ = await chat.type("可以，确认吧")
    check((await course_info(user_id, course_id)).confirmed_at is None and card_of(stream).get("type") == "questionnaire", "not confirmed; a new questionnaire")
    check(not LAUNCH.queued, "nothing started")

    section("小林: confirming in the questionnaire places it; the course chat calls no tool")
    card = await last_card(chat.id)
    async with AsyncSessionLocal() as db:
        before_statements = STATEMENTS
        view_ = await course_builder.get_build(db, user_id=user_id, course_id=course_id)
        check(STATEMENTS - before_statements == 2, f"get_build: {STATEMENTS - before_statements} statements")
    check((view_.step, view_.status) == ("review", "waiting_user"), "review, waiting_user")
    since = fake.say(["已经确认，7 节课排进了日程。"])
    status, stream, _ = await chat.answer(card, ["确认，就按这一版"])
    use_case, _messages, info_seen = fake.chat_seen[since]
    check(status == 200 and use_case == AIUseCase.TEXT_CHAT, "the answer turn runs as the ordinary chat")
    check(f"课程《{s.samples()['syllabus']['name']}》已经确认" in (info_seen.instructions or "") and "不要承诺系统做不到的事" in (info_seen.instructions or ""), "told it was confirmed, and to promise nothing more")
    check(not fake.tool_returns(since) and "ask_course_decision" not in fake.tool_names(since), "no tool called; no decision tool bound")
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    check((build["step"], build["status"]) == ("done", "done"), "the build: done")
    check(set(build) == {"courseId", "conversationId", "step", "status", "error", "updatedAt", "runId", "kind", "runs"}, "the build view's fields")
    check(runs_of(build) == [("build", "succeeded")] and build["runs"][0] == {"runId": build["runId"], "kind": "build", "result": "succeeded", "failedStep": None, "error": None, "revision": None, "version": "confirmed"}, f"its one run: build, succeeded; its version confirmed ({build['runs']})")
    check(await course_events(client, chat.id) == [("ready", "confirmed")], "GET messages: the version's 系统通知 says confirmed")
    cards = await course_cards(client, chat.id)
    check(len(cards) == 1 and cards[0]["run"] == build["runs"][0], "GET messages: the course card carries its run")
    check(await course_tasks(user_id, course_id) == 7, "7 tasks in the schedule")
    days = await task_days(user_id, course_id)
    view = (await client.get(f"/api/v1/courses/{course_id}/schedule")).json()
    start_day = date.fromisoformat(view["periodStart"])
    check([x["plannedDate"] for x in view["lessons"]] == days and view["periodEnd"] == (start_day + timedelta(days=29)).isoformat(), "GET schedule: the tasks' days; 1 个月 = 30 days")
    check(
        view["placement"] == "placed" and days_of(view) == days_of(previewed) and (view["periodStart"], view["periodEnd"]) == (previewed["periodStart"], previewed["periodEnd"]),
        f"confirmed on the same day: placed on exactly the previewed days, the same period ({[day for _, day in days_of(view)]})",
    )
    status, _, body = await chat.answer(card, ["确认，就按这一版"])
    check((status, (body or {}).get("detail")) == (409, "questionnaire_closed") and await task_days(user_id, course_id) == days, "answering it again: 409, the same 7 tasks")
    for path in ("confirm", "retry"):
        response = await client.post(f"/api/v1/courses/{course_id}/build/{path}")
        check(response.status_code in (404, 405), f"POST build/{path} is gone ({response.status_code})")
    fake.say(["好的。"])
    await chat.type("谢谢")
    use_case, _messages, info_seen = fake.last_chat()
    check(use_case == AIUseCase.TEXT_CHAT and "课程生成模式" not in (info_seen.instructions or ""), "after confirming: ordinary chat prompt and model")
    check(
        "read_course_outline" in fake.tool_names() and not {"start_course_generation", "write_course_slots", "ask_questionnaire"} & fake.tool_names(),
        f"tools after confirming: only the outline is left of the course tools ({sorted(fake.tool_names())})",
    )
    replayed = fake.replayed()
    check(
        {"write_course_slots", "ask_questionnaire", "start_course_generation", "read_course_outline", "ask_course_decision"} <= {r[0] for r in replayed},
        "the course tools' calls are still replayed, though no longer bound",
    )
    read = next(r[2] for r in replayed if r[0] == "read_course_outline")
    check(read.get("status") == "ok" and "chapters" not in read and "note" in read, "the replayed outline read: its name and a note, not the outline")
    listed = [c["id"] for c in (await client.get("/api/v1/courses")).json()]
    check(str(course_id) in listed, "GET /courses lists it")
    return course_id


async def first_turn_and_stop(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> uuid.UUID:
    section("handing over on the first turn is refused")
    chat = Chat(client, conversations)
    since = fake.say([START], ["我先确认一下你的需求：竞赛力学，数学到研究生水平，对吗？"])
    # Medium, so the scripted map (16 points) fits when this course is built later.
    status, stream, _ = await chat.type(ZHOU_WORDS, courseBuild={"volume": "medium"})
    assert chat.id is not None
    check([r.get("status") for r in fake.tool_returns(since)] == ["rejected"], "rejected on the first turn")
    check(status == 200 and not card_of(stream) and await conversation_course(user_id, chat.id) is None, "no card, no course")
    check(await slot_table(chat.id) is None, "nothing written: the conversation has no slot table yet")

    section("a stop right after the course card keeps the card, the tool record and the slots")
    fake.say([write(s.stated("zhou"))], ["还差几项，问一下。", round1("zhou")])
    status, stream, _ = await chat.type("对")
    zhou_card = card_of(stream)
    fake.say([write(s.from_questions("zhou"))], [START])
    payload = {"questionnaireId": zhou_card["questionnaireId"], "answers": {q["id"]: [v] for q, v in zip(zhou_card["questions"], s.answers("zhou", "② 第一轮"), strict=True)}}
    async with AsyncSessionLocal() as db:
        context = await prepare_turn(
            db, ChatRequest.model_validate({"conversationId": str(chat.id), "questionnaireAnswer": payload}), CurrentUser(id=user_id, email=None), LAUNCH
        )
    assert context is not None
    stream_gen = stream_turn(context)
    async for chunk in stream_gen:
        if chunk.kind == "tool":
            break
    await stream_gen.aclose()
    await drain_protected_writes()
    course_id = await conversation_course(user_id, chat.id)
    assert course_id is not None
    created.append(course_id)
    message = await last_assistant(chat.id)
    check(message.content_text == "课程开始生成了，进度看下面的课程卡片。" and is_run_card(message.tool_json or {}, course_id, await build_of(client, course_id), "build"), "written with the fallback sentence and the course card")
    log = message.tool_log_json or {}
    check(
        message.raw_parts_json is None and [c["tool"] for c in log.get("calls", [])] == ["write_course_slots", "start_course_generation"] and log.get("silent") is True,
        "the stopped turn has no serialized turn, and has its tool record",
    )
    table = await slot_table(chat.id) or {}
    check(all(f"slot:{slot}" in table for slot in course_builder.SLOTS), "the stopped turn's slots are in the row")
    pairs = await pairs_of(user_id, course_id)
    slots = by_slot("zhou")
    check(pairs == [slots[slot] for slot in course_builder.SLOTS] + [("数学工具的掌握程度", "达到研究生水平")], f"7 qa pairs: the six slots, the extra ({len(pairs)})")
    info = await course_info(user_id, course_id)
    check(info.volume == "medium", "the course's volume")
    view = (await client.get(f"/api/v1/courses/{course_id}/schedule")).json()
    check(view == {"plan": None, "placement": "none", "periodStart": None, "periodEnd": None, "lessons": []}, "不排期: no plan, no dates")
    LAUNCH.queued.clear()
    return course_id


async def long_conversation(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> uuid.UUID:
    section("a long conversation: a questionnaire answered long ago is still reached by its 题号")
    chat = Chat(client, conversations)
    await asked_and_answered(chat, fake, "lin", LIN_WORDS, {"volume": "medium", "schedule": TWO_WEEKENDS})
    assert chat.id is not None
    later = datetime.now(UTC)
    async with AsyncSessionLocal() as db:
        await db.execute(
            insert(AiMessage),
            [
                {
                    "id": uuid.uuid4(),
                    "conversation_id": chat.id,
                    "role": "user" if i % 2 == 0 else "assistant",
                    "content_text": f"闲聊 {i}",
                    "created_at": later + timedelta(seconds=i + 1),
                }
                for i in range(44)
            ],
        )
        await db.commit()
    since = fake.say([write(s.from_questions("lin"))], [START], ["开始生成了。"])
    await chat.type("那就开始吧")
    _, messages, _ = fake.chat_seen[since]
    check(not any("【问卷回答】" in str(p.content) for m in messages if isinstance(m, ModelRequest) for p in m.parts if hasattr(p, "content")), "the answer is outside the model's history window")
    check("  1.1 学到什么程度算够？ → 会做课本上的常规题" in fake.instructions(since), "the slot table still lists its questions under their 题号")
    check([r.get("status") for r in fake.tool_returns(since)] == ["ok", "started"], "filled by 题号, then started")
    course_id = await conversation_course(user_id, chat.id)
    assert course_id is not None
    created.append(course_id)
    pairs = await pairs_of(user_id, course_id)
    slots = by_slot("lin")
    check(pairs == [slots[slot] for slot in course_builder.SLOTS] + [("学习期限", "开学前")], f"7 qa pairs: 3 stated, 3 by 题号, the extra ({len(pairs)})")
    return course_id


async def slot_edits(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
    section("answers replaced, cleared and put back: what the hand-over takes along")
    chat = Chat(client, conversations)
    extra_question = {"title": "每天能学多久？", "options": ["半小时", "一小时", "两小时"]}
    fake.say([write(s.stated("lin"))], ["问几件事。", ask(*s.questionnaire("lin", "② 第一轮"), extra_question)])
    _, stream, _ = await chat.type(LIN_WORDS, courseBuild={"volume": "medium"})
    card = card_of(stream)
    since = fake.say(
        [write(s.from_questions("lin"))],
        # 起点: the questionnaire answer replaced by what the user typed; 讲解风格: cleared ...
        [write({"clear": ["起点", "讲解风格"], "slots": [{"slot": "起点", "answer": "初中物理还记得"}]})],
        # ... and put back.
        [write({"slots": [{"slot": "讲解风格", "from_question": "1.3"}]})],
        [START],
        ["开始生成了。"],
    )
    await chat.answer(card, [*s.answers("lin", "② 第一轮"), "一小时"])
    assert chat.id is not None
    returns = fake.tool_returns(since)
    check([r.get("status") for r in returns] == ["ok", "ok", "ok", "started"], f"three writes, then started ({[r.get('status') for r in returns]})")
    aside = returns[1]["table"].split("填进过、后来被换掉或清掉的题（交接时不带，还要用就重新填）：\n")[-1]
    check(returns[1]["missing"] == ["讲解风格"] and aside.startswith("  1.2 ") and "  1.3 " in aside, "after clearing: the table lists 1.2 and 1.3 as set aside, free to be put back")
    course_id = await conversation_course(user_id, chat.id)
    assert course_id is not None
    created.append(course_id)
    LAUNCH.queued.clear()
    pairs = await pairs_of(user_id, course_id)
    slots = by_slot("lin")
    expected = [
        slots["主题"],
        slots["范围"],
        slots["目的"],
        slots["深度"],
        ("现有基础", "初中物理还记得"),
        slots["讲解风格"],
        ("学习期限", "开学前"),
        ("每天能学多久？", "一小时"),
    ]
    check(pairs == expected, f"handed over: the replaced answer is out, the one put back is in, the one never put into a slot is taken along ({pairs})")
    check(slots["起点"][0] not in [question for question, _ in pairs], "the question whose answer was replaced is not handed over")


async def typed_past(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> uuid.UUID:
    section("the user types instead of answering: that questionnaire closes; what he said is filled in, the rest asked again")
    chat = Chat(client, conversations)
    fake.say([write(s.stated("lin"))], ["问几件事。", round1("lin")])
    _, stream, _ = await chat.type(LIN_WORDS, courseBuild={"volume": "medium"})
    old = card_of(stream)
    assert chat.id is not None
    style = "多举生活里的例子"
    rest = s.questionnaire("lin", "② 第一轮")[:2]  # 深度, 起点: still empty
    since = fake.say(
        [write({"slots": [{"slot": "讲解风格", "answer": style}]})],
        ["记下了。还有两件事，再问一下。", ask(*rest)],
    )
    status, stream, _ = await chat.type(f"我喜欢老师{style}")
    new = card_of(stream)
    check(status == 200 and new.get("type") == "questionnaire" and len(new["questions"]) == 2, "the typed turn: a slot written, a new questionnaire with the two empty items")
    check("他没有交，而是直接打了字" in fake.instructions(since), "the typed turn was told the questionnaire closed")
    old_return = next(r[2] for r in fake.replayed(since) if r[0] == "ask_questionnaire")
    check(old_return["now"].startswith("已关闭"), "its replayed return: closed")
    listed = (await client.get(f"/api/v1/conversations/{chat.id}/messages")).json()
    check([m["tool"]["status"] for m in listed if m["tool"] and m["tool"]["type"] == "questionnaire"] == ["closed", "open"], "GET messages: the old one closed, the new one open")
    status, _, body = await chat.answer(old, s.answers("lin", "② 第一轮"))
    check((status, (body or {}).get("detail")) == (409, "questionnaire_closed"), f"answering the closed one: 409 ({status})")
    by_ref = {"slots": [{"slot": "深度", "from_question": "1.1"}, {"slot": "起点", "from_question": "1.2"}]}
    since = fake.say([write(by_ref)], [START], ["开始生成了。"])
    status, stream, _ = await chat.answer(new, s.answers("lin", "② 第一轮")[:2])
    check("  1.1 学到什么程度算够？ → 会做课本上的常规题" in fake.instructions(since), "the closed one takes no 题号: the new one is 1.x")
    check([r.get("status") for r in fake.tool_returns(since)] == ["ok", "started"], "filled by 题号, then started")
    course_id = uuid.UUID(card_of(stream)["courseId"])
    created.append(course_id)
    LAUNCH.queued.clear()
    slots = by_slot("lin")
    expected = [slots["主题"], slots["范围"], slots["目的"], slots["深度"], slots["起点"], ("讲解风格", style), ("学习期限", "开学前")]
    pairs = await pairs_of(user_id, course_id)
    check(pairs == expected, f"handed over: what he typed, the new questionnaire's answers, nothing of the closed one ({pairs})")
    check(slots["讲解风格"][0] not in [question for question, _ in pairs], "the closed questionnaire's third question is not handed over")
    return course_id


async def late_writes(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
    section("turns that started from the same table: each one's slots stay, and the hand-over reads the row again")
    chat = Chat(client, conversations)
    await asked_and_answered(chat, fake, "lin", LIN_WORDS, {"volume": "medium"})
    assert chat.id is not None
    # Three turns read the row now, before any of them is written: the second
    # and third never see what the turns before them wrote.
    turn_a = await typed_turn(user_id, chat.id, "先记深度")
    turn_b = await typed_turn(user_id, chat.id, "再记别的")
    turn_c = await typed_turn(user_id, chat.id, "开始吧")
    fake.say([write({"slots": [{"slot": "深度", "from_question": "1.1"}]})], ["好。"])
    await finish(turn_a)
    fake.say([write({"slots": [{"slot": "起点", "from_question": "1.2"}, {"slot": "讲解风格", "from_question": "1.3"}]})], ["好。"])
    await finish(turn_b)
    table = await slot_table(chat.id) or {}
    assert turn_b.course is not None and turn_b.course.slots is not None and turn_c.course is not None and turn_c.course.slots is not None
    check("slot:深度" not in turn_b.course.slots.table, "the second turn started from a table without the first turn's slot")
    check(all(f"slot:{slot}" in table for slot in course_builder.SLOTS), f"the row has both turns' slots: the later write was merged, not written over ({sorted(k for k in table if k.startswith('slot:'))})")
    started_with = sorted(k for k in turn_c.course.slots.table if k.startswith("slot:"))
    since = fake.say([START], ["开始了。"])
    await finish(turn_c)
    check(started_with == ["slot:主题", "slot:目的", "slot:范围"], f"the third turn started from a table with three slots empty ({started_with})")
    check([r.get("status") for r in fake.tool_returns(since)] == ["started"], "its hand-over passed: the row was read again right then")
    course_id = await conversation_course(user_id, chat.id)
    assert course_id is not None
    created.append(course_id)
    LAUNCH.queued.clear()
    check(len(await pairs_of(user_id, course_id)) == 7, "7 qa pairs")


async def closed_by_poll(client: AsyncClient, fake: FakeAI, course_id: uuid.UUID, *, said: str) -> None:
    """The lease ran out on a run without a closing: one poll claims it,
    the closing-only run writes it."""
    await expire_lease(course_id)
    await client.get(f"/api/v1/courses/{course_id}/build")
    fake.say(closing(said))
    await LAUNCH_CLOSE.drain()


async def try_again(chat: "Chat", fake: FakeAI, *, said: str = "好，重新开始了。") -> int:
    """Answer the last questionnaire (a retry one) with 再试一次."""
    assert chat.id is not None
    since = fake.say([said])
    await chat.answer(await last_card(chat.id), ["再试一次"])
    return since


async def failures(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, conversations: list[uuid.UUID], course_b: uuid.UUID, course_c: uuid.UUID) -> None:
    section("a task died mid-build (running past its lease, no closing): polling the build closes it, no user message needed")
    chat_b = chat_for(client, conversations, (await build_row(course_b)).conversation_id)
    assert chat_b.id is not None
    await expire_lease(course_b)
    before = len(await messages_of(chat_b.id))
    build = (await client.get(f"/api/v1/courses/{course_b}/build")).json()
    check(
        (build["step"], build["status"]) == ("draw_map", "running") and [q[2] for q in LAUNCH_CLOSE.queued] == ["stalled"],
        f"the first poll claims its closing: running, the closing-only run enqueued with stalled ({build['status']}, {LAUNCH_CLOSE.queued})",
    )
    build = (await client.get(f"/api/v1/courses/{course_b}/build")).json()
    check(build["status"] == "running" and len(LAUNCH_CLOSE.queued) == 1, "the next poll, within the closing's lease, enqueues nothing")
    since = fake.say(closing("这次没生成成，停在「画知识地图」这一步。要再试一次吗？"))
    check(await LAUNCH_CLOSE.drain() == ["failed"], "the closing-only run: failed again, with its closing")
    build = (await client.get(f"/api/v1/courses/{course_b}/build")).json()
    check((build["step"], build["status"], build["error"]["code"]) == ("draw_map", "failed", "stalled") and not LAUNCH_CLOSE.queued, "GET build: draw_map, failed, stalled; nothing owed any more")
    messages = await messages_of(chat_b.id)
    system, answer = messages[-2:]
    check(
        len(messages) == before + 2
        and system.tool_json["event"] == "failed"
        and "停在「画知识地图」这一步，原因代码 stalled" in system.content_text
        and kind_of(answer) == "retry",
        "the conversation's last message: the failure said, the retry questionnaire",
    )
    check("【现在：生成或修改没有成功】" in fake.instructions(since) and not {"read_course_outline", "revise_course"} & fake.tool_names(since), "the closing turn: the failed part of the SOP; no outline, no revision")

    section("再试一次 in the questionnaire: a run starts before the turn; an AI call fails; again, through to review")
    closed_run = build["runId"]
    check(runs_of(build) == [("build", "failed")] and build["runs"][0]["failedStep"] == "draw_map" and build["runs"][0]["error"]["code"] == "stalled", f"its run: build, failed at draw_map, stalled ({build['runs']})")
    since = await try_again(chat_b, fake)
    check(len(LAUNCH.queued) == 1 and "用户刚在问卷里选了「再试一次」，系统已经重新开始" in fake.instructions(since), "a new run started before the turn; the turn was told")
    build = (await client.get(f"/api/v1/courses/{course_b}/build")).json()
    check(build["status"] == "running" and build["error"] is None, "running, error cleared")
    check(
        events(chat_b.last) == ["tool", "delta", "usage", "done"] and is_run_card(card_of(chat_b.last), course_b, build, "retry") and build["runId"] != closed_run,
        f"the program sent the course card of the new run first, kind retry ({events(chat_b.last)})",
    )
    check(runs_of(build) == [("build", "failed"), ("retry", "running")] and build["runs"][1]["revision"] is None, f"GET build: the failed run, then the retry running ({runs_of(build)})")
    check((await last_assistant(chat_b.id)).tool_json == card_of(chat_b.last), "the card is kept on the turn's answer")
    fake.answer(AIUseCase.COURSE_MAP_DRAW, ModelHTTPError(status_code=400, model_name="fake", body="bad request"))
    fake.say(closing("没生成成，停在画知识地图这一步。"))
    check(await LAUNCH.drain() == ["failed"], "the run fails")
    build = (await client.get(f"/api/v1/courses/{course_b}/build")).json()
    check((build["step"], build["error"]["code"]) == ("draw_map", "ai_provider_error"), "draw_map, ai_provider_error")
    check((await course_info(user_id, course_b)).counts.points == 0 and kind_of(await last_assistant(chat_b.id)) == "retry", "no map; the retry questionnaire")
    await try_again(chat_b, fake)
    queue_map_and_syllabus(fake)
    fake.say(closing())
    check(await LAUNCH.drain() == ["review"], "after 再试一次: through to review, closed")
    build = await build_of(client, course_b)
    check(runs_of(build) == [("build", "failed"), ("retry", "failed"), ("retry", "succeeded")], f"three runs: the build and the first retry failed, the second succeeded ({runs_of(build)})")
    check([run["error"] and run["error"]["code"] for run in build["runs"]] == ["stalled", "ai_provider_error", None], "each failed run keeps its own reason")
    cards = await course_cards(client, chat_b.id)
    check(
        [(c["kind"], c["run"]["result"]) for c in cards] == [("build", "failed"), ("retry", "failed"), ("retry", "succeeded")] and [c["runId"] for c in cards] == [run["runId"] for run in build["runs"]],
        "GET messages: three course cards, each with its own run; the old ones stay on their result",
    )

    section("check failed after every redo")
    chat_c = chat_for(client, conversations, (await build_row(course_c)).conversation_id)
    await closed_by_poll(client, fake, course_c, said="停在画知识地图这一步。")
    await try_again(chat_c, fake)
    fake.answer(AIUseCase.COURSE_MAP_DRAW, *[s.draw_output("draft")] * 3)
    fake.say(closing())
    check(await LAUNCH.drain() == ["failed"], "the run fails")
    build = (await client.get(f"/api/v1/courses/{course_c}/build")).json()
    check(
        (build["step"], build["error"]["code"]) == ("draw_map", "ai_output_rejected")
        and build["error"]["problems"] == ["连线绕圈了：速度公式 → v–t 图像 → 速度公式", "「质点」没有任何连线"],
        "draw_map: ai_output_rejected with the last problems",
    )

    section("a course left at the retired map check (a draft in work_json, no map): it shows as drawing, failed")
    draft = {"map_draft": s.knowledge_map("one").model_dump(mode="json")}
    async with AsyncSessionLocal() as db:
        await db.execute(update(CourseBuild).where(CourseBuild.course_id == course_c).values(work_json=draft))
        await db.commit()
    build = (await client.get(f"/api/v1/courses/{course_c}/build")).json()
    check((build["step"], build["status"]) == ("draw_map", "failed"), f"GET build: draw_map, failed ({build['step']}, {build['status']})")

    section("lease ran out; the poll closes it; the old run comes back; 再试一次 draws the map anew and goes through")
    assert chat_c.id is not None
    await try_again(chat_c, fake)
    old = LAUNCH.queued.pop()
    await closed_by_poll(client, fake, course_c, said="停在画知识地图这一步，没有走完。")
    build = (await client.get(f"/api/v1/courses/{course_c}/build")).json()
    check((build["step"], build["status"], build["error"]["code"]) == ("draw_map", "failed", "stalled"), "GET build: draw_map, failed, stalled")
    check(kind_of(await last_assistant(chat_c.id)) == "retry", "closed by the poll: the retry questionnaire")
    await try_again(chat_c, fake)
    new = LAUNCH.queued.pop()
    requests_before = fake.total()
    check(await course_builder.run(*old, close=ccs.close_turn) == "fenced" and fake.total() == requests_before, "the old run: fenced, no AI called")
    queue_map_and_syllabus(fake)
    fake.say(closing())
    draws_before = fake.requests[AIUseCase.COURSE_MAP_DRAW]
    check(await course_builder.run(*new, close=ccs.close_turn) == "review", "the new run: to review")
    check(fake.requests[AIUseCase.COURSE_MAP_DRAW] - draws_before == 2 and await work_of(course_c) == draft, "the map was drawn anew; the old draft stays in work_json, unread")
    check(await course_builder.run(*new, close=ccs.close_turn) == "fenced", "the same run delivered again after it ended: fenced")


async def double_delivery(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
    section("enqueue failed at the hand-over: the next poll closes it")
    chat = Chat(client, conversations)
    fake.say([write(s.stated("lin"))], ["问一下。", round1("lin")])
    _, stream, _ = await chat.type(LIN_WORDS, courseBuild={"volume": "medium"})
    card = card_of(stream)
    LAUNCH.broken = True
    fake.say([write(s.from_questions("lin"))], [START], ["开始了。"])
    _, stream, _ = await chat.answer(card, s.answers("lin", "② 第一轮"))
    LAUNCH.broken = False
    assert chat.id is not None
    course_d = uuid.UUID(card_of(stream)["courseId"])
    created.append(course_d)
    record = await build_record(course_d)
    check((record.run_status, record.error_code) == ("failed", "enqueue_failed"), "the card went out; the run failed with enqueue_failed")
    build = (await client.get(f"/api/v1/courses/{course_d}/build")).json()
    check(build["status"] == "running" and [q[2] for q in LAUNCH_CLOSE.queued] == ["enqueue_failed"], "the poll claims its closing with why it ended")
    fake.say(closing("课程没能开始生成。要再试一次吗？"))
    check(await LAUNCH_CLOSE.drain() == ["failed"], "the closing-only run: failed, closed")
    system = (await messages_of(chat.id))[-2]
    check("原因代码 enqueue_failed" in system.content_text and kind_of(await last_assistant(chat.id)) == "retry", "the closing says so, with the retry questionnaire")
    await try_again(chat, fake)
    check(len(LAUNCH.queued) == 1, "再试一次 launches")

    section(DOUBLE_DELIVERY)
    run = LAUNCH.queued.pop()
    print(f"     unused scripted answers before: { {k.value: len(v) for k, v in fake.answers.items() if v} }")
    fake.answers.clear()
    # Both deliveries draw; the one whose write lands goes on to the syllabus.
    fake.answer(AIUseCase.COURSE_MAP_DRAW, s.draw_output("checked"), s.draw_output("checked"))
    fake.answer(AIUseCase.COURSE_SYLLABUS, s.syllabus_output(), s.syllabus_output())
    fake.say(closing(), closing())
    outcomes = sorted(await asyncio.gather(course_builder.run(*run, close=ccs.close_turn), course_builder.run(*run, close=ccs.close_turn)))
    leftover = {k.value: len(v) for k, v in fake.answers.items() if v}
    fake.answers.clear()
    fake.chat.clear()
    check(outcomes[0] == "review" and outcomes[1] in ("stale", "fenced"), f"one delivery writes and goes on, the other discards ({outcomes}; unused: {leftover})")
    info = await course_info(user_id, course_d)
    check((info.counts.points, info.counts.lessons) == (16, 7), f"nothing doubled ({info.counts})")
    ready = [m for m in await messages_of(chat.id) if m.role == "system" and (m.tool_json or {}).get("event") == "ready"]
    check(len(ready) == 1, f"one closing ({len(ready)})")


async def concurrency(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
    section("two hand-overs from one conversation at once")
    chat = Chat(client, conversations)
    fake.say([write(s.stated("lin"))], ["问一下。", round1("lin")])
    _, stream, _ = await chat.type(LIN_WORDS, courseBuild={"volume": "medium"})
    card = card_of(stream)
    fake.say([write(s.from_questions("lin"))], ["收到。"])
    await chat.answer(card, s.answers("lin", "② 第一轮"))
    assert chat.id is not None
    async with AsyncSessionLocal() as db:
        answers = await questionnaire_service.answers_in(db, conversation_id=chat.id)
    request = course_builder.HandOver(
        conversation_id=chat.id,
        original_request=LIN_WORDS,
        settings=course_builder.CourseSettings(volume="medium"),
        table=await slot_table(chat.id) or {},
        questions=submitted_questions(answers),
    )

    async def hand_over() -> course_builder.HandOverResult:
        async with AsyncSessionLocal() as db:
            return await course_builder.hand_over(db, user_id=user_id, request=request, today=date.today(), launch=LAUNCH)

    results = await asyncio.gather(hand_over(), hand_over())
    ids = {r.course_id for r in results}
    created.extend(ids)
    check(len(ids) == 1 and sorted(r.started for r in results) == [False, True], f"one course; one started, one already ({[r.started for r in results]})")
    check(len(LAUNCH.queued) == 1, "one run launched")
    LAUNCH.queued.clear()

    section("deadline must be later than today")
    status, _, body = await Chat(client, conversations).type("想学", courseBuild={"schedule": {"weekdays": [0], "period": "date", "endDate": "2000-01-01"}})
    check((status, (body or {}).get("detail")) == (422, "deadline_not_after_today"), f"422 deadline_not_after_today ({status})")


async def schedule_lock_cases(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID], course_b: uuid.UUID, course_c: uuid.UUID) -> None:
    section("the hand-over fails while the schedule is busy: no course either; the slots filled that turn are kept")
    chat = Chat(client, conversations)
    fake.say([write(s.stated("lin"))], ["问一下。", round1("lin")])
    _, stream, _ = await chat.type(LIN_WORDS, courseBuild={"volume": "medium", "schedule": TWO_WEEKENDS})
    card = card_of(stream)
    assert chat.id is not None
    before = await user_course_count(user_id)
    since = fake.say([write(s.from_questions("lin"))], [START], ["暂时没成功，稍后再试。"])
    async with HeldScheduleLock(user_id):
        started = time.monotonic()
        await chat.answer(card, s.answers("lin", "② 第一轮"))
        waited = time.monotonic() - started
    returns = fake.tool_returns(since)
    check([r["status"] for r in returns] == ["ok", "error"] and "resource_busy" in returns[1]["instruction"], f"error resource_busy after {waited:.1f}s")
    check(await user_course_count(user_id) == before and not LAUNCH.queued and await conversation_course(user_id, chat.id) is None, "no course, no run")
    since = fake.say([START], ["开始了。"])
    await chat.type("再试一次")
    course_e = await conversation_course(user_id, chat.id)
    check(course_e is not None and [r.get("status") for r in fake.tool_returns(since)] == ["started"], "later: started from the table as the failed turn left it")
    if course_e is not None:
        created.append(course_e)
        LAUNCH.queued.clear()

    section("confirming in the questionnaire while the schedule is busy: 409, nothing written, the questionnaire stays open")
    chat_c = chat_for(client, conversations, (await build_row(course_c)).conversation_id)
    assert chat_c.id is not None
    card = await last_card(chat_c.id)
    before = len(await messages_of(chat_c.id))
    async with HeldScheduleLock(user_id):
        started = time.monotonic()
        response = await client.get(f"/api/v1/courses/{course_c}/schedule")
        took = time.monotonic() - started
    preview_c = response.json()
    check(
        response.status_code == 200 and preview_c["placement"] == "preview" and len(preview_c["lessons"]) == 7,
        f"the preview while someone holds the schedule lock: answered, it takes no lock ({response.status_code}, {took:.1f}s)",
    )
    async with HeldScheduleLock(user_id):
        started = time.monotonic()
        status, _, body = await chat_c.answer(card, ["确认，就按这一版"])
        waited = time.monotonic() - started
    check((status, (body or {}).get("detail")) == (409, "resource_busy"), f"answered 确认: 409 resource_busy after {waited:.1f}s")
    info = await course_info(user_id, course_c)
    build = (await client.get(f"/api/v1/courses/{course_c}/build")).json()
    check(info.confirmed_at is None and (build["step"], build["status"]) == ("review", "waiting_user"), "rolled back as a whole: not confirmed, still at review")
    listed = (await client.get(f"/api/v1/conversations/{chat_c.id}/messages")).json()
    check(len(listed) == before and listed[-1]["tool"]["status"] == "open", "the answer was not written; the questionnaire is still open")
    fake.say(["已经确认，课程排进日程了。"])
    status, _, _ = await chat_c.answer(card, ["确认，就按这一版"])
    check(status == 200 and (await course_info(user_id, course_c)).confirmed_at is not None, "answered again: confirmed")
    tasks = await course_tasks(user_id, course_c)
    check(tasks > 0, f"placed into the schedule ({tasks} tasks)")
    placed_c = await schedule_of(client, course_c)
    check(
        placed_c["placement"] == "placed" and days_of(placed_c) == days_of(preview_c) and (placed_c["periodStart"], placed_c["periodEnd"]) == (preview_c["periodStart"], preview_c["periodEnd"]),
        f"with another course's tasks already in the schedule: placed on exactly the previewed days ({[day for _, day in days_of(placed_c)]})",
    )

    section("不排期: confirming in the questionnaire is done at once")
    chat_b = chat_for(client, conversations, (await build_row(course_b)).conversation_id)
    assert chat_b.id is not None
    since = fake.say(["课程定下来了。"])
    status, _, _ = await chat_b.answer(await last_card(chat_b.id), ["确认，就按这一版"])
    build = (await client.get(f"/api/v1/courses/{course_b}/build")).json()
    check(status == 200 and build["step"] == "done", "confirmed: done")
    check(await course_tasks(user_id, course_b) == 0 and "这门课不排期，没有排进日程。" in fake.instructions(since), "no task; told it is not in the schedule")


async def deletions(
    client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, conversations: list[uuid.UUID], course_b: uuid.UUID, course_long: uuid.UUID, course_open: uuid.UUID
) -> None:
    section("the course deleted: the conversation is an ordinary chat")
    async with AsyncSessionLocal() as db:
        conversation_b = (await db.execute(select(CourseBuild.conversation_id).where(CourseBuild.course_id == course_b))).scalar_one()
    response = await client.delete(f"/api/v1/courses/{course_b}")
    check(response.status_code == 204, "DELETE /courses: 204")
    chat = Chat(client, conversations)
    chat.id = conversation_b
    fake.say(["好的。"])
    await chat.type("课程呢？")
    use_case, _messages, _info = fake.last_chat()
    check(use_case == AIUseCase.TEXT_CHAT and not {"read_course_outline", "start_course_generation", "write_course_slots"} & fake.tool_names(), f"ordinary chat, no course tools ({sorted(fake.tool_names())})")

    section("the conversation deleted: a confirmed course stays")
    async with AsyncSessionLocal() as db:
        conversation_long = (await db.execute(select(CourseBuild.conversation_id).where(CourseBuild.course_id == course_long))).scalar_one()
    response = await client.delete(f"/api/v1/conversations/{conversation_long}")
    check(response.status_code == 204, "DELETE /conversations: 204")
    row = await build_row(course_long)
    build = (await client.get(f"/api/v1/courses/{course_long}/build")).json()
    check(row.conversation_id is None and build["conversationId"] is None and build["step"] == "done", "the build's conversation link is cleared; the course is still there")

    section("the conversation deleted: its course not confirmed yet goes with it")
    conversation_open = (await build_row(course_open)).conversation_id
    response = await client.delete(f"/api/v1/conversations/{conversation_open}")
    info = await course_info(user_id, course_open)
    response_build = await client.get(f"/api/v1/courses/{course_open}/build")
    check(response.status_code == 204 and info.deleted_at is not None and response_build.status_code == 404, "the course is deleted; its build answers 404")


async def built_course(chat: "Chat", fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], *, run: bool = True) -> uuid.UUID:
    """小林's course handed over from `chat`; built to review and closed
    when `run`."""
    await asked_and_answered(chat, fake, "lin", LIN_WORDS, {"volume": "medium", "schedule": WORKDAYS_1M})
    fake.say([write(s.from_questions("lin"))], [START], ["开始生成了。"])
    await chat.type("开始吧")
    assert chat.id is not None
    course_id = await conversation_course(user_id, chat.id)
    assert course_id is not None
    created.append(course_id)
    if run:
        queue_map_and_syllabus(fake)
        fake.say(closing())
        await LAUNCH.drain()
    return course_id


async def titles(user_id: uuid.UUID, course_id: uuid.UUID) -> list[str]:
    async with AsyncSessionLocal() as db:
        syllabus = await course_library.get_syllabus(db, user_id=user_id, course_id=course_id)
    assert syllabus is not None
    return [lesson.title for c in syllabus.chapters for u in c.units for lesson in u.lessons]


async def revisions(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
    section("a revision written in 「其他」: nothing is done before the turn; revise_course starts it with his own sentence")
    chat = Chat(client, conversations)
    course_id = await built_course(chat, fake, user_id, created)
    assert chat.id is not None
    words = "把「速度与时间」和「位移与时间」两节合成一节课。"
    check(versions_of(await build_of(client, course_id)) == ["awaiting_confirmation"], "the built version awaits confirmation")
    seen: list[Any] = []

    async def record_now() -> None:
        seen.append(await build_record(course_id))

    fake.at_next_chat.append(record_now)
    since = fake.say([REVISE], ["好，正在按你的意见改，大概一分钟。"])
    status, stream, _ = await chat.answer(await last_card(chat.id), [words])
    check(bool(seen) and seen[0].run_status == "idle" and not seen[0].revisions_json, "when the turn started nothing had been done")
    check("在「其他」里自己写了一句话" in fake.instructions(since) and "revise_course" in fake.tool_names(since), "told he wrote his own words; revise_course is there")
    check([r.get("status") for r in fake.tool_returns(since)] == ["started"], "revise_course: started")
    record = await build_record(course_id)
    request = (record.revisions_json or [{}])[-1]
    check(
        record.run_status == "running" and (request.get("words"), request.get("source"), request.get("outcome")) == (words, "questionnaire", None),
        f"the request is his sentence verbatim, from the questionnaire; a run started ({request})",
    )
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    check((build["step"], build["status"]) == ("revise", "running"), "GET build: revise, running")
    check(
        status == 200 and len(LAUNCH.queued) == 1 and events(stream) == ["tool", "delta", "usage", "done"] and is_run_card(card_of(stream), course_id, build, "revise"),
        f"launched; revise_course sent the course card of the revision's run, kind revise; no questionnaire ({events(stream)})",
    )
    check(
        runs_of(build) == [("build", "succeeded"), ("revise", "running")] and build["runs"][1]["revision"] == {"words": words, "changes": [], "unmet": []},
        f"GET build: the build succeeded, the revision running with his words ({runs_of(build)})",
    )
    check(versions_of(build) == ["on_hold", None] and await course_events(client, chat.id) == [("ready", "on_hold")], "while it is being revised the built version is on hold")

    section("the revision runs: the syllabus replaced, the request in the requirements, the closing says what changed")
    fake.answer(AIUseCase.COURSE_REVISE, merged_lessons())
    since = fake.say(closing("改好了：两节合成了一节，现在 6 节课。"))
    check(await LAUNCH.drain() == ["review"], "the run: revised, then review")
    info = await course_info(user_id, course_id)
    check((info.counts.points, info.counts.lessons) == (16, 6), f"16 points, 6 lessons ({info.counts})")
    check((await pairs_of(user_id, course_id))[-1] == ("修改意见（第 1 次）", words), "the request is the last qa pair: 修改意见（第 1 次）")
    build = await build_of(client, course_id)
    revised = build["runs"][-1]
    check(
        runs_of(build) == [("build", "succeeded"), ("revise", "succeeded")] and "课数：7 节变成 6 节。" in revised["revision"]["changes"] and revised["revision"]["unmet"] == [],
        f"GET build: the revision succeeded, with what changed as sentences ({revised['revision']})",
    )
    check(not any(line.startswith("- ") for line in revised["revision"]["changes"]), "the sentences carry no list marks")
    check(versions_of(build) == ["superseded", "awaiting_confirmation"], f"the old version is superseded, the new one awaits confirmation ({versions_of(build)})")
    check(await course_events(client, chat.id) == [("ready", "superseded"), ("revised", "awaiting_confirmation")], "GET messages: each version's 系统通知 carries where it stands")
    preview = await schedule_of(client, course_id)
    check(preview["placement"] == "preview" and len(preview["lessons"]) == 6, "the preview is of the version now: 6 lessons")
    request = (await build_record(course_id)).revisions_json[-1]
    check((request["outcome"], request["number"]) == ("revised", 1) and "课数：7 节变成 6 节" in request["diff"], "dealt with: revised, the 1st, with what changed")
    system, answer = (await messages_of(chat.id))[-2:]
    check(
        system.tool_json["event"] == "revised"
        and system.tool_json["runId"] == build["runId"]
        and "这是第 1 次修改，还可以改 4 次" in system.content_text
        and f"用户的修改意见（原文）：{words}" in system.content_text
        and "- 课数：7 节变成 6 节。" in system.content_text
        and "    第 5 课「速度、位移与时间」" in system.content_text,
        "the 系统通知: the request, what changed, the version now",
    )
    check(kind_of(answer) == "review" and "已经改过 1 次，还可以改 4 次" in fake.instructions(since), "the review questionnaire again; the progress counts the revision")

    section("a question written in 「其他」: no revision; the questionnaire again")
    since = fake.say([OUTLINE], ["第 3 课讲质点、参考系和位移。", DECIDE])
    status, stream, _ = await chat.answer(await last_card(chat.id), ["第 3 课讲什么？"])
    check(not LAUNCH.queued and (await course_info(user_id, course_id)).counts.lessons == 6, "nothing started, the course unchanged")
    check(card_of(stream).get("type") == "questionnaire" and kind_of(await last_assistant(chat.id)) == "review", "the review questionnaire again")

    section("a typed revision (the model failing right after revise_course): the turn is written; the revision fails: nothing changes; 再试一次 (its model failing) takes the same request")
    before_titles = await titles(user_id, course_id)
    words2 = "每节课的标题改得口语一点，别太像课本。"
    before = len(await messages_of(chat.id))
    fake.say([REVISE], BROKEN)
    status, stream, _ = await chat.type(words2)
    said = [d["text"] for e, d in stream if e == "delta"]
    check(
        status == 200 and events(stream)[-1] == "done" and "error" not in events(stream) and said == [ccs.REVISION_STARTED_TEXT],
        f"the model failed after revise_course started the revision: the fallback sentence, then done ({events(stream)})",
    )
    messages = await messages_of(chat.id)
    log = messages[-1].tool_log_json or {}
    check(
        len(messages) == before + 2 and messages[-2].content_text == words2 and messages[-1].content_text == ccs.REVISION_STARTED_TEXT,
        "his words and the fallback sentence are in the conversation",
    )
    check(
        [(c["tool"], c["result"]["status"]) for c in log.get("calls", [])] == [("revise_course", "started")] and log.get("silent") is True,
        "with the tool record of the revision started; kept as not the model's words",
    )
    check(
        events(stream) == ["tool", "delta", "done"] and is_run_card(messages[-1].tool_json or {}, course_id, await build_of(client, course_id), "revise") and card_of(stream) == messages[-1].tool_json,
        f"and the course card of the revision's run, sent before the model failed ({events(stream)})",
    )
    request = (await build_record(course_id)).revisions_json[-1]
    check((request["words"], request["source"]) == (words2, "typed"), "the request: the whole typed message")
    fake.answer(AIUseCase.COURSE_REVISE, BROKEN)
    fake.say(closing("这次修改没成功，课程还是上一版。"))
    check(await LAUNCH.drain() == ["failed"], "the revision fails")
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    # A 503 is the timeout class (transient).
    check((build["step"], build["status"], build["error"]["code"]) == ("revise", "failed", "ai_timeout"), f"GET build: revise, failed, ai_timeout ({build['error']})")
    check(versions_of(build) == ["superseded", "on_hold", None], f"a revision failed and not decided: the version it was about is on hold ({versions_of(build)})")
    check(await titles(user_id, course_id) == before_titles and (await course_info(user_id, course_id)).counts.points == 16, "the map and the syllabus are as they were")
    system, answer = (await messages_of(chat.id))[-2:]
    check(system.tool_json["event"] == "revise_failed" and "课程还是上一版" in system.content_text and kind_of(answer) == "revise_failed", "the closing: revise_failed, with its questionnaire")
    check(answer.tool_json["questions"][0]["options"] == ["再试一次", "不改了，用上一版"], "再试一次 / 不改了，用上一版")
    before = len(await messages_of(chat.id))
    fake.say(BROKEN)
    status, stream, _ = await chat.answer(await last_card(chat.id), ["再试一次"])
    build = await build_of(client, course_id)
    check(
        status == 200 and events(stream) == ["tool", "delta", "done"] and stream[1][1]["text"] == "已经重新开始修改。" and is_run_card(card_of(stream), course_id, build, "retry"),
        f"the model failed after 再试一次 was carried out: the retry's course card, the fallback sentence (修改, not 生成), then done ({events(stream)})",
    )
    check(
        runs_of(build)[-2:] == [("revise", "failed"), ("retry", "running")] and build["runs"][-2]["failedStep"] == "revise" and [run["revision"]["words"] for run in build["runs"][-2:]] == [words2, words2],
        f"GET build: the revision failed at revise, its retry running, both with the same words ({runs_of(build)})",
    )
    messages = await messages_of(chat.id)
    check(len(messages) == before + 2 and messages[-2].content_text.endswith("回答：再试一次") and messages[-1].content_text == "已经重新开始修改。" and messages[-1].tool_json == card_of(stream), "the answer, the fallback sentence and the card are written")
    record = await build_record(course_id)
    check(record.run_status == "running" and len(record.revisions_json) == 2 and record.revisions_json[-1]["words"] == words2, "a run started with the same request")
    fake.answer(AIUseCase.COURSE_REVISE, BROKEN)
    fake.say(closing("又没成功。"))
    check(await LAUNCH.drain() == ["failed"], "it fails again")

    section("不改了，用上一版 (its model failing): the request dropped, back at review, the questionnaire from the program")
    fake.say(BROKEN)
    status, stream, _ = await chat.answer(await last_card(chat.id), ["不改了，用上一版"])
    check(status == 200 and events(stream)[-1] == "done" and "error" not in events(stream), f"ends with done ({events(stream)})")
    said = [d["text"] for e, d in stream if e == "delta"]
    check(said == ["好的，这次不改了，课程还是上一版。"] and card_of(stream).get("type") == "questionnaire", "the fallback sentence and the program's review questionnaire")
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    record = await build_record(course_id)
    check((build["step"], build["status"]) == ("review", "waiting_user") and record.revisions_json[-1]["outcome"] == "dropped" and not LAUNCH.queued, "back at review; the request dropped")
    check(
        runs_of(build) == [("build", "succeeded"), ("revise", "succeeded"), ("revise", "failed"), ("retry", "abandoned")]
        and (build["runs"][-1]["failedStep"], build["runs"][-1]["error"]["code"]) == ("revise", "ai_timeout")
        and build["kind"] == "retry",
        f"GET build: the last failed run is abandoned, the one before it stays failed ({runs_of(build)})",
    )
    check(versions_of(build) == ["superseded", "awaiting_confirmation", None, None], f"given up: the version it was about awaits confirmation again ({versions_of(build)})")
    check(
        await course_events(client, chat.id) == [("ready", "superseded"), ("revised", "awaiting_confirmation"), ("revise_failed", None), ("revise_failed", None)],
        "GET messages: the two versions with where they stand; the failed closings carry no version",
    )
    cards = await course_cards(client, chat.id)
    check(
        [(c["kind"], c["run"]["result"]) for c in cards] == runs_of(build) and [c["runId"] for c in cards] == [run["runId"] for run in build["runs"]],
        f"GET messages: four course cards, one per run, each on its own result ({[(c['kind'], c['run']['result']) for c in cards]})",
    )
    check(cards[1]["run"]["revision"]["words"] == words and cards[2]["run"]["revision"]["words"] == words2 and cards[0]["run"]["revision"] is None, "the revising runs carry their own request")
    check(kind_of(await last_assistant(chat.id)) == "review", "the review questionnaire")

    section("a revision that changes nothing: nothing written, not counted; the closing's model fails and a fallback is written")
    pairs_before = await pairs_of(user_id, course_id)
    fake.say([REVISE], ["好，我试试。"])
    await chat.type("知识点太多了，砍到 5 个就行。")
    unmet = "中度的课至少要 11 个知识点，砍不到 5 个"
    fake.answer(AIUseCase.COURSE_REVISE, revised_output(syllabus=merged_lessons()["syllabus"], unmet=[unmet]))
    fake.say(BROKEN)
    check(await LAUNCH.drain() == ["review"], "the run: unchanged, then review")
    record = await build_record(course_id)
    check(record.revisions_json[-1]["outcome"] == "unchanged" and record.revisions_json[-1]["number"] is None, "dealt with: unchanged, not numbered")
    build = await build_of(client, course_id)
    check(
        runs_of(build)[-1] == ("revise", "unchanged") and build["runs"][-1]["revision"]["changes"] == [] and build["runs"][-1]["revision"]["unmet"] == [unmet] and build["status"] == "waiting_user",
        f"GET build: that run is unchanged, with why ({build['runs'][-1]})",
    )
    check(versions_of(build) == ["superseded", "awaiting_confirmation", None, None, None], f"nothing changed: no new version, the same one awaits confirmation again ({versions_of(build)})")
    check((await course_events(client, chat.id))[-1] == ("unchanged", None), "its 系统通知 carries no version")
    check(await pairs_of(user_id, course_id) == pairs_before and (await course_info(user_id, course_id)).counts.lessons == 6, "nothing written to the course")
    system, answer = (await messages_of(chat.id))[-2:]
    check(system.tool_json["event"] == "unchanged" and "这一次不算在修改次数里，还可以改 4 次" in system.content_text, "the 系统通知: no change, not counted")
    check(answer.content_text.startswith("这次没有改动，课程还是原来那一版。原因：") and kind_of(answer) == "review", "the closing's model failed: the fallback sentence with why, and the questionnaire")
    check((answer.tool_log_json or {}).get("silent") is True, "kept as not the model's words")

    section("the 6th revision is refused")
    # Four more revisions that changed the course, after the real ones (which the runs point at): five in all.
    done = [
        *(await build_record(course_id)).revisions_json,
        *({"words": f"第 {n} 次", "source": "typed", "at": datetime.now(UTC).isoformat(), "outcome": "revised", "number": n} for n in range(2, 6)),
    ]
    async with AsyncSessionLocal() as db:
        await db.execute(update(CourseBuild).where(CourseBuild.course_id == course_id).values(revisions_json=done))
        await db.commit()
    since = fake.say([REVISE], ["修改次数用完了，可以确认这一版，或者重新建一门。"])
    await chat.type("再把标题改短一点。")
    returns = fake.tool_returns(since)
    check([r.get("status") for r in returns] == ["rejected"] and "修改次数已经用完" in returns[0]["instruction"], "revise_course: rejected, used up")
    check(not LAUNCH.queued and (await build_record(course_id)).run_status == "idle" and "修改次数用完了" in fake.instructions(since), "nothing started; the progress says so")

    section("确认 (its model failing): confirmed, the fallback sentence, done; afterwards a revision has no tool")
    fake.say(BROKEN)
    status, stream, _ = await chat.answer(await last_card(chat.id), ["确认，就按这一版"])
    check(status == 200 and events(stream) == ["delta", "done"] and stream[0][1]["text"] == "已经确认，课程排进日程了。", f"the fallback sentence, then done ({events(stream)})")
    check((await course_info(user_id, course_id)).confirmed_at is not None and (await last_assistant(chat.id)).content_text == "已经确认，课程排进日程了。", "confirmed; the turn written")
    build = await build_of(client, course_id)
    check(versions_of(build) == ["superseded", "confirmed", None, None, None], f"the version that was awaiting is confirmed; the first stays superseded ({versions_of(build)})")
    since = fake.say(["课程已经确认了，改不了。"])
    await chat.type("把标题改口语一点")
    check(not {"revise_course", "ask_course_decision"} & fake.tool_names(since) and not LAUNCH.queued, "after confirming: no revise_course, nothing started")


async def dead_tasks(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
    section("a task died before its closing (the content written): polling closes it with the review questionnaire")
    chat = Chat(client, conversations)
    course_id = await built_course(chat, fake, user_id, created, run=False)
    assert chat.id is not None
    queue_map_and_syllabus(fake)

    async def killed(_closing: course_builder.Closing) -> course_builder.WriteClosing:
        raise RuntimeError("worker killed (smoke)")

    run = LAUNCH.queued.pop()
    try:
        await course_builder.run(*run, close=killed)
    except RuntimeError:
        pass
    record = await build_record(course_id)
    check(record.run_status == "running" and record.closed_run_id is None and (await course_info(user_id, course_id)).counts.lessons == 7, "the content is there; still marked running, no closing")
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    check((build["step"], build["status"]) == ("review", "running") and not LAUNCH_CLOSE.queued, "within the closing's lease: review, running; nothing claimed")
    await expire_lease(course_id)
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    check((build["step"], build["status"]) == ("review", "running") and len(LAUNCH_CLOSE.queued) == 1, "past it: the poll claims the closing, answers running")
    await client.get(f"/api/v1/courses/{course_id}/build")
    check(len(LAUNCH_CLOSE.queued) == 1, "the next poll enqueues nothing")

    section("the closing-only run delivered twice: one closing")
    queued = LAUNCH_CLOSE.queued.pop()
    fake.say(closing(), closing())
    outcomes = sorted(
        await asyncio.gather(*(course_builder.close_run(queued[0], queued[1], code=queued[2], close=ccs.close_turn) for _ in range(2)))
    )
    fake.chat.clear()
    ready = [m for m in await messages_of(chat.id) if m.role == "system"]
    check(outcomes == ["fenced", "review"] and len(ready) == 1, f"one writes, the other finds the run over ({outcomes}; {len(ready)} closing)")
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    check((build["step"], build["status"]) == ("review", "waiting_user") and kind_of(await last_assistant(chat.id)) == "review", "review, waiting_user; the review questionnaire")

    section("a run owing its closing when the user types first: that turn's questionnaire is its closing")
    chat_f = Chat(client, conversations)
    course_f = await built_course(chat_f, fake, user_id, created, run=False)
    assert chat_f.id is not None
    run_f = LAUNCH.queued.pop()
    await course_builder.give_up(*run_f, code=course_builder.INTERNAL_ERROR)
    since = fake.say(["这次没生成成功，停在「画知识地图」这一步。"])
    status, stream, _ = await chat_f.type("怎么样了？")
    check("【现在：生成或修改没有成功】" in fake.instructions(since) and card_of(stream).get("type") == "questionnaire", "the turn ends with the retry questionnaire (from the program)")
    record = await build_record(course_f)
    check(record.closed_run_id == run_f[1] and record.run_status == "failed", "the run is marked closed")
    build = (await client.get(f"/api/v1/courses/{course_f}/build")).json()
    check(build["status"] == "failed" and not LAUNCH_CLOSE.queued, "the poll after enqueues nothing")


def parts_of(messages: list[ModelMessage]) -> list[tuple[str, str]]:
    """(part kind, its text) of every part a request was sent, in order."""
    return [(part.part_kind, str(getattr(part, "content", ""))) for message in messages for part in message.parts]


async def interleaved(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
    section(INTERLEAVED)
    chat = Chat(client, conversations)
    course_id = await built_course(chat, fake, user_id, created, run=False)
    assert chat.id is not None
    queue_map_and_syllabus(fake)
    # While the typed turn's model is answering, the run goes to its end,
    # closing turn included: the closing's request is made inside the typed
    # turn's, so its scripted step comes first.
    fake.at_next_chat.append(LAUNCH.drain)
    closing_said, reply = "课程生成好了，请过目。", "还在生成，稍等一下。"
    since = fake.say(closing(closing_said), [reply])
    status, stream, _ = await chat.type("怎么样了？")
    check(
        "【现在：系统正在生成或修改课程】" in fake.instructions(since) and "ask_course_decision" not in fake.tool_names(since),
        "the turn started while building: the building part of the SOP, no decision tool",
    )
    new_card = card_of(stream)
    check(
        status == 200 and events(stream) == ["delta", "usage", "tool", "done"] and new_card.get("questions", [{}])[0].get("options", [None])[0] == "确认，就按这一版",
        f"by its end the course is at review: the build was read again and the program sent the review questionnaire ({events(stream)})",
    )
    rows = (await messages_of(chat.id))[-4:]
    check(
        [(m.role, m.content_text[:6]) for m in rows] == [("user", "怎么样了？"), ("system", "【系统通知】"), ("assistant", closing_said[:6]), ("assistant", reply[:6])],
        f"stored order: his message, the 系统通知, the closing answer, the turn's answer ({[m.role for m in rows]})",
    )
    listed = (await client.get(f"/api/v1/conversations/{chat.id}/messages")).json()
    check(
        [m["tool"]["status"] for m in listed[-2:]] == ["closed", "open"] and listed[-1]["tool"]["questionnaireId"] == new_card.get("questionnaireId"),
        "GET messages: the closing's questionnaire is closed (the turn's answer follows it), the turn's is open",
    )
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    check((build["step"], build["status"]) == ("review", "waiting_user") and kind_of(rows[-1]) == "review", "review, waiting_user")

    section("the turn after: a user message right before the 系统通知 and two answers in a row are replayed; 先不确认 gets no decision tool")
    since = fake.say(["好的，想好了随时告诉我。"])
    status, stream, _ = await chat.answer(new_card, ["先不确认，我再看看"])
    _use_case, messages, _info = fake.chat_seen[since]
    tail = parts_of(messages)[-9:]
    check(
        [kind for kind, _ in tail] == ["user-prompt", "user-prompt", "text", "tool-call", "tool-return", "text", "tool-call", "tool-return", "user-prompt"]
        and tail[0][1] == "怎么样了？"
        and tail[1][1].startswith("【系统通知】")
        and (tail[2][1], tail[5][1]) == (closing_said, reply)
        and tail[8][1].startswith("【问卷回答】"),
        f"the history as stored: user, 系统通知 (in the user's place), the closing answer and its call, the turn's answer and its call ({[kind for kind, _ in tail]})",
    )
    decisions = [r[2] for r in fake.replayed(since) if r[0] == "ask_course_decision"]
    check(
        [r["now"][:3] for r in decisions[-2:]] == ["已关闭", "用户已"],
        f"the two questionnaires' returns: the closing's closed, the turn's answered ({[r.get('now') for r in decisions[-2:]]})",
    )
    check(
        status == 200 and "ask_course_decision" not in fake.tool_names(since) and "read_course_outline" in fake.tool_names(since),
        f"after 先不确认: no decision tool, the outline stays ({sorted(fake.tool_names(since))})",
    )
    check(not card_of(stream) and "系统什么都没做" in fake.instructions(since), "no questionnaire this turn; told nothing was done")

    section("then typing brings the questionnaire back, and 确认 confirms")
    fake.say(["要确认的话，在问卷里点一下。"])
    status, stream, _ = await chat.type("那就这样吧")
    check(card_of(stream).get("type") == "questionnaire" and (await course_info(user_id, course_id)).confirmed_at is None, "the review questionnaire again; not confirmed by typing")
    fake.say(["已经确认，课程排进日程了。"])
    status, _, _ = await chat.answer(card_of(stream), ["确认，就按这一版"])
    check(status == 200 and (await course_info(user_id, course_id)).confirmed_at is not None, "confirmed")


async def fake_smoke(client: AsyncClient, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
    fake = FakeAI()
    fake.install()
    await xiao_lin(client, fake, user_id, created, conversations)
    course_b = await first_turn_and_stop(client, fake, user_id, created, conversations)
    course_c = await long_conversation(client, fake, user_id, created, conversations)
    await slot_edits(client, fake, user_id, created, conversations)
    course_open = await typed_past(client, fake, user_id, created, conversations)
    await late_writes(client, fake, user_id, created, conversations)
    await failures(client, fake, user_id, conversations, course_b, course_c)
    await double_delivery(client, fake, user_id, created, conversations)
    await concurrency(client, fake, user_id, created, conversations)
    await schedule_lock_cases(client, fake, user_id, created, conversations, course_b, course_c)
    await revisions(client, fake, user_id, created, conversations)
    await dead_tasks(client, fake, user_id, created, conversations)
    await interleaved(client, fake, user_id, created, conversations)
    await deletions(client, fake, user_id, conversations, course_b, course_c, course_open)
    section("connections while a builder model answers")
    single = [(sc, uc, n) for sc, uc, n in fake.pool_during_calls if sc not in (DOUBLE_DELIVERY, INTERLEAVED)]
    busy = [(sc, uc, n) for sc, uc, n in single if n]
    check(bool(single) and not busy, f"no pooled connection checked out while a builder model answered ({len(single)} requests; busy: {busy})")


# ---------- real models ----------


class Meter:
    """Times every builder call (generate) and counts its model requests."""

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
            record: dict[str, Any] = {"use_case": use_case.value, "pool_at_start": checked_out()}
            try:
                output = await original(client, use_case, prompt, output_type, **kwargs)
            except Exception as error:
                record.update(outcome=f"error: {getattr(error, 'code', type(error).__name__)}", problems=getattr(error, "problems", None))
                raise
            else:
                record.update(outcome="ok")
                return output
            finally:
                usage = usages[index] if len(usages) > index else None
                record.update(
                    seconds=round(time.monotonic() - started, 1),
                    requests=getattr(usage, "requests", None),
                    total_tokens=getattr(usage, "total_tokens", None),
                    redo_problems=[m.split("output failed the check: ", 1)[-1] for m in redo_logs[logged:]],
                )
                meter.calls.append(record)
                print(f"{elapsed()}      call {record['use_case']}: {record['outcome']}, {record['seconds']}s, requests {record['requests']}, tokens {record['total_tokens']}")
                for problems in record["redo_problems"]:
                    print(f"{elapsed()}        redo because: {problems}")

        ai_client_module.AIClient.generate = generate  # type: ignore[assignment]


def answers_for(card: dict[str, Any]) -> list[str]:
    """The doc's answer where it is one of the question's options, otherwise
    the first option."""
    doc = [r["answer"] for r in s.rows("lin", "② 第一轮") + s.rows("lin", "④ 第二轮")]
    return [next((a for a in doc if a in q["options"]), q["options"][0]) for q in card["questions"]]


REAL_REVISION = "每节课的标题改得口语一点，别太像课本。"


async def real_review(
    client: AsyncClient, chat: Chat, user_id: uuid.UUID, course_id: uuid.UUID, report: dict[str, Any], *, wait: Any
) -> None:
    """After the build (real models): its closing turn, one revision written
    in 「其他」, then 确认 in the questionnaire. `wait` runs what was started
    (inline, or polling a worker) and returns the build."""
    assert chat.id is not None
    system, answer = (await messages_of(chat.id))[-2:]
    report["closing"] = {"event": (system.tool_json or {}).get("event"), "said": answer.content_text, "kind": kind_of(answer)}
    print(f"     closing: {report['closing']}")
    check(system.role == "system" and (system.tool_json or {}).get("event") == "ready" and kind_of(answer) == "review", "the closing turn: ready, with the review questionnaire")
    before = await titles(user_id, course_id)
    section("real models: a revision written in 「其他」")
    started = time.monotonic()
    status, stream, error = await chat.answer(await last_card(chat.id), [REAL_REVISION])
    said = "".join(d.get("text", "") for e, d in stream if e == "delta")
    report["revision_turn"] = {"seconds": round(time.monotonic() - started, 1), "status": status, "said": said, "card": card_of(stream).get("type"), "error": error}
    print(f"     revision turn: {report['revision_turn']}")
    record = await build_record(course_id)
    check(bool(record.revisions_json) and record.revisions_json[-1]["words"] == REAL_REVISION, "the course chat called revise_course: the request is his sentence")
    if not record.revisions_json:
        return
    check(is_run_card(card_of(stream), course_id, await build_of(client, course_id), "revise"), f"the turn carries the course card of the revision's run ({card_of(stream)})")
    started = time.monotonic()
    build = await wait()
    report["revision_seconds"] = round(time.monotonic() - started, 1)
    after = await titles(user_id, course_id)
    system, answer = (await messages_of(chat.id))[-2:]
    report["revision"] = {
        "build": build,
        "record": (await build_record(course_id)).revisions_json[-1],
        "titles_before": before,
        "titles_after": after,
        "closing": {"event": (system.tool_json or {}).get("event"), "said": answer.content_text, "kind": kind_of(answer)},
    }
    print(f"     revision: {report['revision_seconds']}s -> {build['step']} / {build['status']}; closing {report['revision']['closing']}")
    print(f"     titles before: {before}\n     titles after:  {after}")
    check(build["step"] == "review" and (system.tool_json or {}).get("event") in ("revised", "unchanged") and kind_of(answer) == "review", "revised; the closing with the review questionnaire")
    section("real models: 确认 in the questionnaire")
    info = await course_info(user_id, course_id)
    previewed = await schedule_of(client, course_id)
    report["versions_before_confirming"] = await course_events(client, chat.id)
    print(f"     before confirming: {report['versions_before_confirming']}; preview {previewed['placement']}, {[day for _, day in days_of(previewed)]}")
    status, stream, _ = await chat.answer(await last_card(chat.id), ["确认，就按这一版"])
    report["confirm_turn"] = "".join(d.get("text", "") for e, d in stream if e == "delta")
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    report["runs"] = build["runs"]
    cards = await course_cards(client, chat.id)
    print(f"     runs: {runs_of(build)}; course cards: {[(c['kind'], (c['run'] or {}).get('result')) for c in cards]}")
    check(
        [(c["kind"], c["run"]["result"]) for c in cards] == runs_of(build) and runs_of(build)[0] == ("build", "succeeded") and runs_of(build)[-1][0] == "revise",
        "one course card per run, each with its own result",
    )
    check(status == 200 and build["step"] == "done", f"confirmed: done ({report['confirm_turn']!r})")
    placed = await schedule_of(client, course_id)
    report["schedule"] = {"previewed": previewed, "placed": placed}
    check(
        previewed["placement"] == "preview" and placed["placement"] == "placed" and bool(placed["lessons"]) and days_of(placed) == days_of(previewed),
        "placed on exactly the days previewed before confirming",
    )
    report["versions"] = await course_events(client, chat.id)
    check(
        [state for _, state in report["versions"] if state is not None][-1] == "confirmed" and versions_of(build).count("confirmed") == 1,
        f"the last version is confirmed, the ones before it superseded ({report['versions']})",
    )
    check(await course_tasks(user_id, course_id) == info.counts.lessons, f"{info.counts.lessons} tasks in the schedule")


async def real_chat(client: AsyncClient, conversations: list[uuid.UUID], report: dict[str, Any]) -> tuple[uuid.UUID | None, Chat]:
    """The course chat on the real model until it hands over (at most 6 turns)."""
    chat = Chat(client, conversations)
    turns: list[dict[str, Any]] = []
    body: dict[str, Any] = {"messages": [{"role": "user", "content": LIN_WORDS}], "courseBuild": {"volume": "medium", "schedule": WORKDAYS_1M}}
    for _ in range(6):
        started = time.monotonic()
        status, stream, error = await chat.send(body)
        seconds = round(time.monotonic() - started, 1)
        text_out = "".join(d.get("text", "") for e, d in stream if e == "delta")
        card = card_of(stream)
        turns.append({"seconds": seconds, "status": status, "said": text_out, "card": card, "error": error})
        print(f"{elapsed()}      turn {len(turns)}: {status} {seconds}s card={card.get('type')} said={text_out[:80]!r}")
        if status != 200:
            break
        if card.get("type") == "course_build":
            report["chat"] = turns
            assert chat.id is not None
            async with AsyncSessionLocal() as db:
                answers = await questionnaire_service.answers_in(db, conversation_id=chat.id)
                log = (
                    await db.execute(
                        select(AiMessage.tool_log_json)
                        .where(AiMessage.conversation_id == chat.id, AiMessage.role == "assistant")
                        .order_by(AiMessage.created_at)
                    )
                ).scalars().all()
            report["slot_table"] = SlotState(table=await slot_table(chat.id) or {}, questions=submitted_questions(answers)).text()
            report["tool_calls_by_turn"] = [[f"{c['step']}:{c['tool']}" for c in (entry or {}).get("calls", [])] for entry in log]
            print("     slot table at the hand-over:\n       " + report["slot_table"].replace("\n", "\n       "))
            print(f"     tool calls by turn (step:tool): {report['tool_calls_by_turn']}")
            return uuid.UUID(card["courseId"]), chat
        if card.get("type") == "questionnaire":
            answers = {q["id"]: [v] for q, v in zip(card["questions"], answers_for(card), strict=True)}
            body = {"questionnaireAnswer": {"questionnaireId": card["questionnaireId"], "answers": answers}}
        else:
            body = {"messages": [{"role": "user", "content": "好的，就这些，可以开始了。"}]}
    report["chat"] = turns
    return None, chat


async def real_smoke(client: AsyncClient, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
    from ai import init_ai_runtime, shutdown_ai_runtime  # noqa: PLC0415 — real models only
    from ai.config import routes_for  # noqa: PLC0415

    init_ai_runtime()
    meter = Meter()
    meter.install()
    for use_case in AIUseCase:
        if use_case.value.startswith("course_"):
            print(f"     route {use_case.value}: " + " -> ".join(f"{r.platform}/{r.model} ({r.timeout_s}s)" for r in routes_for(use_case)))
    report_path = Path("/tmp/course_builder_real_ai.json")
    report: dict[str, Any] = {"words": LIN_WORDS}
    try:
        section("real models: 小林's course chat")
        course_id, chat = await real_chat(client, conversations, report)
        check(course_id is not None, "the course chat handed over")
        if course_id is None:
            return
        created.append(course_id)
        report["course_id"] = str(course_id)
        info = await course_info(user_id, course_id)
        report["qa_pairs"] = [p.model_dump() for p in info.qa_pairs or []]
        section("real models: the build and its closing turn")
        build_began = time.monotonic()
        ended = await LAUNCH.drain()
        report["build_seconds"] = round(time.monotonic() - build_began, 1)
        build = await build_of(client, course_id)
        print(f"     run ended: {ended} -> {build['step']} / {build['status']} in {report['build_seconds']}s")
        report.update({"failed": build} if build["status"] == "failed" else {})
        check(build["step"] == "review", f"the real build reaches review ({build['step']}, {build['status']}, {build.get('error')})")
        async with AsyncSessionLocal() as db:
            km = await course_library.get_knowledge_map(db, user_id=user_id, course_id=course_id)
            syllabus = await course_library.get_syllabus(db, user_id=user_id, course_id=course_id)
        if km is not None and km.points:
            name_of = {p.id: p.name for p in km.points}
            report["knowledge_map"] = {"points": [p.name for p in km.points], "edges": [[name_of[e.before], name_of[e.after]] for e in km.edges]}
        if syllabus is not None and syllabus.chapters:
            report["syllabus"] = syllabus.model_dump(mode="json")
        if build["step"] == "review":

            async def inline() -> dict[str, Any]:
                await LAUNCH.drain()
                return (await client.get(f"/api/v1/courses/{course_id}/build")).json()

            await real_review(client, chat, user_id, course_id, report, wait=inline)
        async with AsyncSessionLocal() as db:
            ledger = (
                await db.execute(
                    select(AiUsageLog.use_case, AiUsageLog.success, AiUsageLog.latency_ms, AiUsageLog.total_tokens, AiUsageLog.error_type)
                    .where(AiUsageLog.course_id == course_id)
                    .order_by(AiUsageLog.created_at)
                )
            ).all()
        report["ledger"] = [dict(row._mapping) for row in ledger]
        for row in ledger:
            print(f"       {row.use_case}: success={row.success} {row.latency_ms}ms tokens={row.total_tokens} {row.error_type or ''}")
        check(all(c["pool_at_start"] == 0 for c in meter.calls), "no pooled connection checked out when a builder call started")
        limits = {u.value: routes_for(u)[0].timeout_s for u in AIUseCase if u.value.startswith("course_map") or u.value in ("course_syllabus", "course_revise")}
        slow = [(c["use_case"], c["seconds"]) for c in meter.calls if c["use_case"] in limits and c["requests"] == 1 and c["seconds"] > limits[c["use_case"]]]
        check(not slow, f"every single-request call within its route timeout ({slow})")
    finally:
        report["calls"] = meter.calls
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), "utf-8")
        print(f"     report written to {report_path}")
        await shutdown_ai_runtime()


# ---------- through a local Celery worker ----------


async def polled_build(client: AsyncClient, course_id: uuid.UUID) -> dict[str, Any]:
    """GET build as the page polls it, until nothing is running any more
    (15 minutes at most)."""
    began = time.monotonic()
    while True:
        polled = await build_of(client, course_id)
        if polled["status"] != "running" or time.monotonic() - began > 900:
            break
        await asyncio.sleep(3)
    print(f"     polled {time.monotonic() - began:.0f}s -> {polled['step']} / {polled['status']} {polled.get('error')}")
    return polled


async def worker_smoke(client: AsyncClient, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
    from ai import init_ai_runtime, shutdown_ai_runtime  # noqa: PLC0415

    init_ai_runtime()
    try:
        section("through Redis and a local worker (real models)")
        report: dict[str, Any] = {}
        course_id, chat = await real_chat(client, conversations, report)
        check(course_id is not None, "the course chat handed over (the build was enqueued)")
        if course_id is None:
            return
        created.append(course_id)

        built_id = course_id

        async def polled() -> dict[str, Any]:
            return await polled_build(client, built_id)

        build = await polled()
        check(build["step"] == "review" and build["status"] == "waiting_user", "the worker built it to review and wrote its closing")
        if build["step"] == "review":
            await real_review(client, chat, user_id, course_id, report, wait=polled)
        async with AsyncSessionLocal() as session:
            ledger = (await session.execute(select(AiUsageLog.use_case, AiUsageLog.success).where(AiUsageLog.course_id == course_id))).all()
        succeeded = {entry.use_case for entry in ledger if entry.success}
        check(
            {"course_map_draw", "course_syllabus", "course_revise"} <= succeeded,
            f"ledger rows written by the worker, one use case per builder call: {[(entry.use_case, entry.success) for entry in ledger]}",
        )
        Path("/tmp/course_builder_via_worker.json").write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), "utf-8")
    finally:
        await shutdown_ai_runtime()


# ---------- main ----------


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", required=True, type=uuid.UUID)
    parser.add_argument("--real-ai", action="store_true")
    parser.add_argument("--via-worker", action="store_true", help="enqueue for a running local worker (real models)")
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[union-attr]
    SECTIONS["total"] = 3 if args.via_worker else 4 if args.real_ai else FAKE_SECTIONS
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
        app.dependency_overrides[get_launch_close] = lambda: LAUNCH_CLOSE
    created: list[uuid.UUID] = []
    conversations: list[uuid.UUID] = []
    started = time.monotonic()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://smoke", timeout=600) as client:
            if args.via_worker:
                await worker_smoke(client, user_id, created, conversations)
            elif args.real_ai:
                await real_smoke(client, user_id, created, conversations)
            else:
                await fake_smoke(client, user_id, created, conversations)
                app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=uuid.uuid4(), email=None)
                response = await client.get(f"/api/v1/courses/{created[0]}/build")
                check(response.status_code == 404, "someone else's build: 404")
    finally:
        app.dependency_overrides.clear()
        await drain_protected_writes()
        async with AsyncSessionLocal() as db:
            await db.execute(delete(ScheduleTask).where(ScheduleTask.user_id == user_id))
            await db.execute(delete(ScheduleOverdueRecord).where(ScheduleOverdueRecord.user_id == user_id))
            if created:
                await db.execute(delete(Course).where(Course.id.in_(created)))
            if conversations:
                await db.execute(delete(AiConversation).where(AiConversation.id.in_(conversations)))
            await db.commit()
            left = (await db.execute(select(func.count()).select_from(CourseBuild).where(CourseBuild.user_id == user_id))).scalar_one()
        print(f"\ncleanup: {len(set(created))} courses and {len(conversations)} conversations removed, course_builds left for the user: {left}")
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
