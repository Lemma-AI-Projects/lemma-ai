"""Course builder smoke on the real database, through the HTTP endpoints: a
课程生成模式 conversation (POST /api/v1/chat) settles the requirements and
hands over, then the build runs to review and is confirmed into the schedule.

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
the script runs course_builder.run itself, so it can check that no pooled
connection is checked out while a builder model is answering.

--real-ai: one complete course for Xiao Lin on the default models — the
course chat with a scripted user (the doc's answer where it is one of a
question's options, otherwise the first option), then the build, then
confirming — reporting every turn's and call's time, the slot table, the qa
pairs, knowledge map and syllabus (also written to
/tmp/course_builder_real_ai.json).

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
from api.v1.course_builds import get_launch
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
STARTED = time.monotonic()
SECTIONS = {"done": 0, "total": 0}
FAKE_SECTIONS = 26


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


def ask(*questions: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    return ("ask_questionnaire", {"questions": list(questions)})


def write(args: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    return ("write_course_slots", args)


START = ("start_course_generation", {})
OUTLINE = ("read_course_outline", {})


def _last_prompt_at(messages: list[ModelMessage]) -> int:
    """Index of the message carrying this turn's user prompt."""
    return max(
        index
        for index, message in enumerate(messages)
        if isinstance(message, ModelRequest) and any(isinstance(p, UserPromptPart) for p in message.parts)
    )


class FakeAI:
    """Builder calls answer from per-use-case queues; chat requests (the
    course chat and ordinary chat) answer from one queue of steps — text
    pieces stream first, then tool calls."""

    def __init__(self) -> None:
        self.answers: dict[AIUseCase, list[Any]] = defaultdict(list)
        self.chat: list[list[Any]] = []
        self.chat_seen: list[tuple[AIUseCase, list[ModelMessage], AgentInfo]] = []
        self.requests: dict[AIUseCase, int] = defaultdict(int)
        self.pool_during_calls: list[tuple[str, str, int]] = []
        self.ledger: list[dict[str, Any]] = []

    def install(self) -> None:
        async def persist(record: dict[str, Any], **ids: Any) -> None:
            self.ledger.append({**record, **ids})

        ai_usage_module._persist = persist  # type: ignore[assignment]
        ai_client_module.resolve = self.model_for  # type: ignore[assignment]

    def answer(self, use_case: AIUseCase, *answers: Any) -> None:
        self.answers[use_case].extend(answers)

    def say(self, *steps: list[Any]) -> int:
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
            step = self.chat.pop(0)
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
        return 200, frames(response.text), None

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
    since = fake.say([START], [write(last_slot)], [START], ["需求齐了，课程开始生成了，几分钟后在卡片上过目、确认。"])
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
    check(card["type"] == "course_build", "the course card")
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
    check(view == {"plan": WORKDAYS_1M, "periodStart": None, "periodEnd": None, "lessons": []}, "the schedule plan as the home page sent it")
    build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
    check((build["step"], build["status"], build["conversationId"]) == ("draw_map", "running", str(chat.id)), f"GET build: draw_map, running ({build['step']}, {build['status']})")
    listed = await client.get(f"/api/v1/conversations/{chat.id}/messages")
    tools = [m["tool"] for m in listed.json() if m["tool"]]
    check([t["type"] for t in tools] == ["questionnaire", "questionnaire_answer", "questionnaire", "questionnaire_answer", "course_build"], f"history tools: {[t['type'] for t in tools]}")

    section("小林: after the hand-over the table is closed; the refusal is in the history; handing over again gives the same course")
    since = fake.say([START], ["课程已经在生成了，看卡片上的进度。"])
    status, stream, _ = await chat.type("再开始一次")
    instructions = fake.instructions(since)
    check("课程正在生成" in instructions and "画知识地图" in instructions, "progress in the SOP: generating, drawing the map")
    check("讲解风格：你喜欢老师怎么讲？ → 多举生活里的例子（问卷 1.3）" in instructions and "还空着：（无）" in instructions, "the table is still shown, complete")
    check("write_course_slots" not in fake.tool_names(since) and "start_course_generation" in fake.tool_names(since), f"write_course_slots is gone ({sorted(fake.tool_names(since))})")
    starts = [r[2] for r in fake.replayed(since) if r[0] == "start_course_generation"]
    check(
        [r["status"] for r in starts] == ["rejected", "started"] and starts[0]["missing"] == ["讲解风格"] and "table" not in starts[0],
        "the refused hand-over is in the replayed history: what was missing, without the table",
    )
    check([r.get("status") for r in fake.tool_returns(since)] == ["already_started"], "already_started")
    check(card_of(stream) == {"type": "course_build", "courseId": str(course_id)}, "the course card again")
    check(len(LAUNCH.queued) == 1, "nothing more launched")

    section("小林: the build runs to review in two steps; the outline can be read")
    queue_map_and_syllabus(fake)
    before = dict(fake.requests)
    check(await LAUNCH.drain() == ["review"], "the run goes from the map straight to the syllabus, then review")
    calls = {k.value: fake.requests[k] - before.get(k, 0) for k in fake.requests if fake.requests[k] - before.get(k, 0)}
    check(calls == {"course_map_draw": 2, "course_syllabus": 2}, f"requests: draw 2 (one redo), syllabus 2 (one redo) ({calls})")
    info = await course_info(user_id, course_id)
    check((info.counts.points, info.counts.edges, info.counts.lessons) == (16, 16, 7), f"16 points, 16 edges, 7 lessons ({info.counts})")
    check(await work_of(course_id) == {}, "work_json is not used")
    rows = [r for r in fake.ledger if r["course_id"] == str(course_id)]
    check([r["use_case"] for r in rows] == ["course_map_draw", "course_syllabus"], "one ledger row per builder call, each with the course id")
    since = fake.say([OUTLINE], ["一共 7 节课。"])
    await chat.type("课程里都有什么？")
    check("read_course_outline" in fake.tool_names(since) and "课程已经生成好了" in fake.instructions(since), "the outline tool is there; progress: ready for review")
    outline = next(r for r in fake.tool_returns(since) if r.get("status") == "ok")
    check(outline["name"] == s.samples()["syllabus"]["name"] and sum(len(u["lessons"]) for c in outline["chapters"] for u in c["units"]) == 7, "the outline is the stored syllabus")

    section("小林: confirming places it; the conversation keeps only the outline")
    async with AsyncSessionLocal() as db:
        before_statements = STATEMENTS
        view_ = await course_builder.get_build(db, user_id=user_id, course_id=course_id)
        check(STATEMENTS - before_statements == 2, f"get_build: {STATEMENTS - before_statements} statements")
    check((view_.step, view_.status) == ("review", "waiting_user"), "review, waiting_user")
    response = await client.post(f"/api/v1/courses/{course_id}/build/confirm")
    build = response.json()
    check(response.status_code == 200 and (build["step"], build["status"]) == ("done", "done"), "confirm (with placing): 200, done")
    check(set(build) == {"courseId", "conversationId", "step", "status", "error", "updatedAt"}, "the build view's fields")
    check(await course_tasks(user_id, course_id) == 7, "7 tasks in the schedule")
    days = await task_days(user_id, course_id)
    view = (await client.get(f"/api/v1/courses/{course_id}/schedule")).json()
    start_day = date.fromisoformat(view["periodStart"])
    check([x["plannedDate"] for x in view["lessons"]] == days and view["periodEnd"] == (start_day + timedelta(days=29)).isoformat(), "GET schedule: the tasks' days; 1 个月 = 30 days")
    response = await client.post(f"/api/v1/courses/{course_id}/build/confirm")
    check(response.status_code == 200 and await task_days(user_id, course_id) == days, "confirm again: same 7 tasks on the same days")
    response = await client.post(f"/api/v1/courses/{course_id}/build/retry")
    check(response.status_code == 202 and response.json()["status"] == "done" and not LAUNCH.queued, "retry on a done build: nothing starts")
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
        {"write_course_slots", "ask_questionnaire", "start_course_generation", "read_course_outline"} <= {r[0] for r in replayed},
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
    check(message.content_text == "课程开始生成了，进度看下面的课程卡片。" and message.tool_json == {"type": "course_build", "courseId": str(course_id)}, "written with the fallback sentence and the course card")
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
    check(view == {"plan": None, "periodStart": None, "periodEnd": None, "lessons": []}, "不排期: no plan")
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


async def typed_past(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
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


async def failures(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], course_b: uuid.UUID, course_c: uuid.UUID) -> None:
    section("AI call failed, then retried through to review")
    await client.post(f"/api/v1/courses/{course_b}/build/retry")
    LAUNCH.queued.clear()
    async with AsyncSessionLocal() as db:
        await db.execute(update(CourseBuild).where(CourseBuild.course_id == course_b).values(lease_until=func.now() - text("interval '1 second'")))
        await db.commit()
    await client.post(f"/api/v1/courses/{course_b}/build/retry")
    fake.answer(AIUseCase.COURSE_MAP_DRAW, ModelHTTPError(status_code=400, model_name="fake", body="bad request"))
    check(await LAUNCH.drain() == ["failed"], "the run fails")
    build = (await client.get(f"/api/v1/courses/{course_b}/build")).json()
    check((build["step"], build["error"]["code"]) == ("draw_map", "ai_provider_error"), "draw_map, ai_provider_error")
    info = await course_info(user_id, course_b)
    check(info.counts.points == 0, "no map")
    response = await client.post(f"/api/v1/courses/{course_b}/build/retry")
    check(response.status_code == 202 and response.json()["status"] == "running" and response.json()["error"] is None, "retry: 202, running, error cleared")
    queue_map_and_syllabus(fake)
    check(await LAUNCH.drain() == ["review"], "after retry: through to review")

    section("check failed after every redo")
    fake.answer(AIUseCase.COURSE_MAP_DRAW, *[s.draw_output("draft")] * 3)
    async with AsyncSessionLocal() as db:
        await db.execute(update(CourseBuild).where(CourseBuild.course_id == course_c).values(lease_until=func.now() - text("interval '1 second'")))
        await db.commit()
    await client.post(f"/api/v1/courses/{course_c}/build/retry")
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

    section("lease ran out; the old run comes back; the retry draws the map anew and goes through")
    await client.post(f"/api/v1/courses/{course_c}/build/retry")
    old = LAUNCH.queued.pop()
    async with AsyncSessionLocal() as db:
        await db.execute(update(CourseBuild).where(CourseBuild.course_id == course_c).values(lease_until=func.now() - text("interval '1 second'")))
        await db.commit()
    build = (await client.get(f"/api/v1/courses/{course_c}/build")).json()
    check((build["step"], build["status"], build["error"]["code"]) == ("draw_map", "failed", "stalled"), "GET build: draw_map, failed, stalled")
    await client.post(f"/api/v1/courses/{course_c}/build/retry")
    new = LAUNCH.queued.pop()
    requests_before = fake.total()
    check(await course_builder.run(*old) == "fenced" and fake.total() == requests_before, "the old run: fenced, no AI called")
    queue_map_and_syllabus(fake)
    draws_before = fake.requests[AIUseCase.COURSE_MAP_DRAW]
    check(await course_builder.run(*new) == "review", "the new run: to review")
    check(fake.requests[AIUseCase.COURSE_MAP_DRAW] - draws_before == 2 and await work_of(course_c) == draft, "the map was drawn anew; the old draft stays in work_json, unread")
    check(await course_builder.run(*new) == "fenced", "the same run delivered again after it ended: fenced")


async def double_delivery(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
    section("enqueue failed at the hand-over")
    chat = Chat(client, conversations)
    fake.say([write(s.stated("lin"))], ["问一下。", round1("lin")])
    _, stream, _ = await chat.type(LIN_WORDS, courseBuild={"volume": "medium"})
    card = card_of(stream)
    LAUNCH.broken = True
    fake.say([write(s.from_questions("lin"))], [START], ["开始了。"])
    _, stream, _ = await chat.answer(card, s.answers("lin", "② 第一轮"))
    LAUNCH.broken = False
    course_d = uuid.UUID(card_of(stream)["courseId"])
    created.append(course_d)
    build = (await client.get(f"/api/v1/courses/{course_d}/build")).json()
    check((build["status"], build["error"]["code"]) == ("failed", "enqueue_failed"), "the card went out; the build shows enqueue_failed")
    response = await client.post(f"/api/v1/courses/{course_d}/build/retry")
    check(response.json()["status"] == "running" and len(LAUNCH.queued) == 1, "retry launches")

    section(DOUBLE_DELIVERY)
    run = LAUNCH.queued.pop()
    print(f"     unused scripted answers before: { {k.value: len(v) for k, v in fake.answers.items() if v} }")
    fake.answers.clear()
    # Both deliveries draw; the one whose write lands goes on to the syllabus.
    fake.answer(AIUseCase.COURSE_MAP_DRAW, s.draw_output("checked"), s.draw_output("checked"))
    fake.answer(AIUseCase.COURSE_SYLLABUS, s.syllabus_output(), s.syllabus_output())
    outcomes = sorted(await asyncio.gather(course_builder.run(*run), course_builder.run(*run)))
    leftover = {k.value: len(v) for k, v in fake.answers.items() if v}
    fake.answers.clear()
    check(outcomes[0] == "review" and outcomes[1] in ("stale", "fenced"), f"one delivery writes and goes on, the other discards ({outcomes}; unused: {leftover})")
    info = await course_info(user_id, course_d)
    check((info.counts.points, info.counts.lessons) == (16, 7), f"nothing doubled ({info.counts})")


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

    section("confirming while the schedule is busy: nothing changes")
    async with HeldScheduleLock(user_id):
        started = time.monotonic()
        response = await client.post(f"/api/v1/courses/{course_c}/build/confirm")
        waited = time.monotonic() - started
    check((response.status_code, response.json().get("detail")) == (409, "resource_busy"), f"confirm: 409 resource_busy after {waited:.1f}s")
    info = await course_info(user_id, course_c)
    build = (await client.get(f"/api/v1/courses/{course_c}/build")).json()
    check(info.confirmed_at is None and (build["step"], build["status"]) == ("review", "waiting_user"), "rolled back as a whole: not confirmed, still at review")
    responses = await asyncio.gather(
        client.post(f"/api/v1/courses/{course_c}/build/confirm"),
        client.post(f"/api/v1/courses/{course_c}/build/confirm"),
    )
    codes = sorted(r.status_code for r in responses)
    check(200 in codes and set(codes) <= {200, 409}, f"two pages confirm at once: {codes}")

    section("不排期: confirming is done at once")
    response = await client.post(f"/api/v1/courses/{course_b}/build/confirm")
    check(response.status_code == 200 and response.json()["step"] == "done", "confirm: 200, done")
    check(await course_tasks(user_id, course_b) == 0, "no task")


async def deletions(client: AsyncClient, fake: FakeAI, user_id: uuid.UUID, conversations: list[uuid.UUID], course_b: uuid.UUID, course_long: uuid.UUID) -> None:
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

    section("the conversation deleted: the course stays")
    async with AsyncSessionLocal() as db:
        conversation_long = (await db.execute(select(CourseBuild.conversation_id).where(CourseBuild.course_id == course_long))).scalar_one()
    response = await client.delete(f"/api/v1/conversations/{conversation_long}")
    check(response.status_code == 204, "DELETE /conversations: 204")
    row = await build_row(course_long)
    build = (await client.get(f"/api/v1/courses/{course_long}/build")).json()
    check(row.conversation_id is None and build["conversationId"] is None, "the build's conversation link is cleared; the course is still there")


async def fake_smoke(client: AsyncClient, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
    fake = FakeAI()
    fake.install()
    await xiao_lin(client, fake, user_id, created, conversations)
    course_b = await first_turn_and_stop(client, fake, user_id, created, conversations)
    course_c = await long_conversation(client, fake, user_id, created, conversations)
    await slot_edits(client, fake, user_id, created, conversations)
    await typed_past(client, fake, user_id, created, conversations)
    await late_writes(client, fake, user_id, created, conversations)
    await failures(client, fake, user_id, created, course_b, course_c)
    await double_delivery(client, fake, user_id, created, conversations)
    await concurrency(client, fake, user_id, created, conversations)
    await schedule_lock_cases(client, fake, user_id, created, conversations, course_b, course_c)
    await deletions(client, fake, user_id, conversations, course_b, course_c)
    section("connections while a builder model answers")
    single = [(sc, uc, n) for sc, uc, n in fake.pool_during_calls if sc != DOUBLE_DELIVERY]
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


async def real_chat(client: AsyncClient, conversations: list[uuid.UUID], report: dict[str, Any]) -> uuid.UUID | None:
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
            return uuid.UUID(card["courseId"])
        if card.get("type") == "questionnaire":
            answers = {q["id"]: [v] for q, v in zip(card["questions"], answers_for(card), strict=True)}
            body = {"questionnaireAnswer": {"questionnaireId": card["questionnaireId"], "answers": answers}}
        else:
            body = {"messages": [{"role": "user", "content": "好的，就这些，可以开始了。"}]}
    report["chat"] = turns
    return None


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
        course_id = await real_chat(client, conversations, report)
        check(course_id is not None, "the course chat handed over")
        if course_id is None:
            return
        created.append(course_id)
        report["course_id"] = str(course_id)
        info = await course_info(user_id, course_id)
        report["qa_pairs"] = [p.model_dump() for p in info.qa_pairs or []]
        section("real models: the build")
        outcomes = await LAUNCH.drain()
        build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
        print(f"     run ended: {outcomes} -> {build['step']} / {build['status']}")
        if build["status"] == "failed":
            report["failed"] = build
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
            info = await course_info(user_id, course_id)
            response = await client.post(f"/api/v1/courses/{course_id}/build/confirm")
            check(response.status_code == 200 and response.json()["step"] == "done", "confirm (with placing): done")
            check(await course_tasks(user_id, course_id) == info.counts.lessons, f"{info.counts.lessons} tasks in the schedule")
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
        limits = {u.value: routes_for(u)[0].timeout_s for u in AIUseCase if u.value.startswith("course_map") or u.value == "course_syllabus"}
        slow = [(c["use_case"], c["seconds"]) for c in meter.calls if c["use_case"] in limits and c["requests"] == 1 and c["seconds"] > limits[c["use_case"]]]
        check(not slow, f"every single-request call within its route timeout ({slow})")
    finally:
        report["calls"] = meter.calls
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), "utf-8")
        print(f"     report written to {report_path}")
        await shutdown_ai_runtime()


# ---------- through a local Celery worker ----------


async def worker_smoke(client: AsyncClient, user_id: uuid.UUID, created: list[uuid.UUID], conversations: list[uuid.UUID]) -> None:
    from ai import init_ai_runtime, shutdown_ai_runtime  # noqa: PLC0415

    init_ai_runtime()
    try:
        section("through Redis and a local worker (real models)")
        report: dict[str, Any] = {}
        course_id = await real_chat(client, conversations, report)
        check(course_id is not None, "the course chat handed over (the build was enqueued)")
        if course_id is None:
            return
        created.append(course_id)
        started = time.monotonic()
        while True:
            build = (await client.get(f"/api/v1/courses/{course_id}/build")).json()
            if build["status"] != "running" or time.monotonic() - started > 900:
                break
            await asyncio.sleep(5)
        print(f"     polled {time.monotonic() - started:.0f}s -> {build['step']} / {build['status']} {build.get('error')}")
        check(build["step"] == "review" and build["status"] == "waiting_user", "the worker built it to review")
        async with AsyncSessionLocal() as db:
            rows = (await db.execute(select(AiUsageLog.use_case, AiUsageLog.success).where(AiUsageLog.course_id == course_id))).all()
        succeeded = {r.use_case for r in rows if r.success}
        check(succeeded == {"course_map_draw", "course_syllabus"}, f"ledger rows written by the worker, one use case per builder call: {[(r.use_case, r.success) for r in rows]}")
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
    SECTIONS["total"] = 1 if args.via_worker else 2 if args.real_ai else FAKE_SECTIONS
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
