"""Questionnaire smoke on the real database, through POST /api/v1/chat and the
conversation endpoints. The model is scripted (the framework's FunctionModel
behind the real ai_client), so tool loop, end of turn, fallback sentence,
persistence and status all run for real; the usage ledger is kept in memory.

Run (from backend/):
    uv run python scripts/smoke_questionnaire.py --user-id <profile uuid>

Every conversation it creates is deleted at the end.
"""

import argparse
import asyncio
import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from httpx import ASGITransport, AsyncClient
from pydantic_ai.messages import ModelMessage, ModelRequest, ModelResponse, ToolCallPart, ToolReturnPart, UserPromptPart
from pydantic_ai.models.function import AgentInfo, DeltaToolCall, FunctionModel
from sqlalchemy import delete, select

import ai.client as ai_client_module
import ai.usage as ai_usage_module
from core.aio import drain_protected_writes
from core.config import settings
from core.database import AsyncSessionLocal, engine
from core.security import CurrentUser, get_current_user
from main import app
from models.ai_conversation import AiConversation, AiMessage
from models.profile import Profile
from schemas.ai import ChatRequest
from services.chat_service import prepare_turn, stream_turn

FAILURES: list[str] = []
STARTED = time.monotonic()
FALLBACK = "请先回答下面几个问题。"
# A phrase of the note a typed turn gets when it closes the questionnaire.
CLOSED_NOTE = "他没有交，而是直接打了字"


def check(condition: bool, label: str) -> None:
    print(f"[{time.monotonic() - STARTED:5.1f}s] " + ("PASS " if condition else "FAIL ") + label)
    if not condition:
        FAILURES.append(label)


def section(title: str) -> None:
    print(f"\n# {title}")


# ---------- the scripted model ----------


class Model:
    """Each model request answers the next queued step: text pieces stream
    first, then tool calls. Records what every request was sent."""

    def __init__(self) -> None:
        self.steps: list[list[Any]] = []
        self.seen: list[tuple[list[ModelMessage], AgentInfo]] = []

    def install(self) -> None:
        async def persist(record: dict[str, Any], **ids: Any) -> None:
            pass

        ai_usage_module._persist = persist  # type: ignore[assignment]
        ai_client_module.resolve = lambda use_case: FunctionModel(stream_function=self._stream)  # type: ignore[assignment]

    def queue(self, *steps: list[Any] | BaseException) -> int:
        """Queue steps; returns the request count before them."""
        self.steps.extend(steps)
        return len(self.seen)

    async def _stream(self, messages: list[ModelMessage], info: AgentInfo):  # noqa: ANN202
        self.seen.append((list(messages), info))
        step = self.steps.pop(0)
        if isinstance(step, BaseException):
            raise step  # the request fails before any output
        for item in step:
            if isinstance(item, str):
                yield item
        calls = [item for item in step if isinstance(item, tuple)]
        for index, (name, args) in enumerate(calls):
            yield {index: DeltaToolCall(name=name, json_args=json.dumps(args, ensure_ascii=False), tool_call_id=f"c{len(self.seen)}-{index}")}

    def last_prompt(self) -> str:
        messages, _ = self.seen[-1]
        prompts = [p.content for m in messages if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, UserPromptPart)]
        return str(prompts[-1])

    def last_instructions(self) -> str:
        return self.seen[-1][1].instructions or ""

    def last_tool_names(self) -> list[str]:
        return [tool.name for tool in self.seen[-1][1].function_tools]

    def replayed(self, index: int = -1) -> list[tuple[str, Any, Any]]:
        """(tool, arguments, return) of every tool call in the history a
        request was sent, oldest first."""
        messages, _ = self.seen[index]
        calls = {p.tool_call_id: p for m in messages if isinstance(m, ModelResponse) for p in m.parts if isinstance(p, ToolCallPart)}
        returns = [p for m in messages if isinstance(m, ModelRequest) for p in m.parts if isinstance(p, ToolReturnPart)]
        return [(r.tool_name, calls[r.tool_call_id].args, r.content) for r in returns if r.tool_call_id in calls]

    def shape(self, index: int = -1) -> list[str]:
        """The history a request was sent, one word per part."""
        messages, _ = self.seen[index]
        return [f"{m.kind}:{part.part_kind}" for m in messages for part in m.parts]


def ask(*titles: str, multiple: tuple[str, ...] = ()) -> tuple[str, dict[str, Any]]:
    return (
        "ask_questionnaire",
        {
            "questions": [
                {"title": title, "options": ["选项甲", "选项乙", "选项丙"], "multiple": title in multiple}
                for title in titles
            ]
        },
    )


# ---------- helpers ----------


def frames(body: str) -> list[tuple[str, dict[str, Any]]]:
    out = []
    for block in body.split("\n\n"):
        lines = block.strip().splitlines()
        if not lines:
            continue
        event = lines[0].removeprefix("event: ")
        data = json.loads(lines[1].removeprefix("data: "))
        out.append((event, data))
    return out


async def post_chat(client: AsyncClient, body: dict[str, Any]) -> tuple[int, str | None, list[tuple[str, dict[str, Any]]], Any]:
    response = await client.post("/api/v1/chat", json=body)
    await drain_protected_writes()
    if response.status_code != 200:
        return response.status_code, None, [], response.json()
    return 200, response.headers.get("X-Conversation-Id"), frames(response.text), None


async def messages_of(client: AsyncClient, conversation_id: str) -> list[dict[str, Any]]:
    return (await client.get(f"/api/v1/conversations/{conversation_id}/messages")).json()


async def rows_of(conversation_id: str) -> list[AiMessage]:
    async with AsyncSessionLocal() as db:
        return list(
            (
                await db.execute(
                    select(AiMessage).where(AiMessage.conversation_id == uuid.UUID(conversation_id)).order_by(AiMessage.created_at)
                )
            ).scalars()
        )


def events(stream: list[tuple[str, dict[str, Any]]]) -> list[str]:
    return [event for event, _ in stream]


def tool_of(stream: list[tuple[str, dict[str, Any]]]) -> dict[str, Any]:
    return next(data for event, data in stream if event == "tool")


# ---------- the scenario ----------


async def scenario(client: AsyncClient, model: Model, user: CurrentUser, created: list[str]) -> None:
    section("1. a new conversation: the model speaks, then asks; the turn ends there")
    before = model.queue(
        ["先了解一下你的情况。", ask("你现在掌握到什么程度？", "想重点练哪几类？", multiple=("想重点练哪几类？",))],
        ["不该被调用"],
    )
    status, conversation_id, stream, _ = await post_chat(client, {"messages": [{"role": "user", "content": "我想练二分查找"}]})
    assert conversation_id is not None
    created.append(conversation_id)
    check(status == 200, "POST /chat: 200")
    check(len(model.seen) - before == 1, f"the model was called once ({len(model.seen) - before})")
    model.steps.clear()
    check(events(stream) == ["delta", "tool", "usage", "done"], f"events: {events(stream)}")
    card = tool_of(stream)
    check(card["type"] == "questionnaire" and [q["id"] for q in card["questions"]] == ["q1", "q2"], "the card has ids q1, q2")
    rows = await rows_of(conversation_id)
    check([r.role for r in rows] == ["user", "assistant"], "the pair is written")
    check(rows[1].content_text == "先了解一下你的情况。" and rows[1].tool_json == card, "assistant text is what came before the call; tool_json is the card")
    check((rows[1].raw_parts_json or {}).get("messages", [{}])[-1].get("kind") == "request", "raw_parts keeps the unsent tool return")
    log = rows[1].tool_log_json or {}
    check(
        [c["tool"] for c in log.get("calls", [])] == ["ask_questionnaire"]
        and log["calls"][0]["args"]["questions"][0]["title"] == "你现在掌握到什么程度？"
        and log["calls"][0]["result"] == {"status": "sent", "questionnaireId": card["questionnaireId"]}
        and (log["calls"][0]["step"], log["calls"][0]["at"]) == (1, len("先了解一下你的情况。"))
        and "silent" not in log,
        "the tool record is written with the turn: the call as given, its return, where it sat",
    )
    check(rows[0].tool_log_json is None, "the user message has no tool record")
    listed = await messages_of(client, conversation_id)
    check(listed[1]["tool"]["status"] == "open", "GET messages: the card is open")
    check(not any("tool_log" in key.lower().replace("_", "") or key == "toolLog" for key in listed[1]), f"GET messages does not return the tool record ({sorted(listed[1])})")

    section("2. answering: the model reads the answer as text; the user message keeps questions and answers")
    model.queue(["收到，按你的情况来。"])
    answer = {"questionnaireId": card["questionnaireId"], "answers": {"q1": ["选项乙"], "q2": ["选项甲", "旋转数组"]}}
    status, _, stream, body = await post_chat(client, {"conversationId": conversation_id, "questionnaireAnswer": answer})
    check(status == 200 and events(stream) == ["delta", "usage", "done"], f"answer turn: {status} {events(stream)} {body or ''}")
    if status != 200:
        return
    prompt = model.last_prompt()
    check(prompt.startswith("【问卷回答】") and "回答：选项甲；旋转数组（自己写的）" in prompt, "the model read the written-out answer")
    check(
        model.shape() == ["request:user-prompt", "response:text", "response:tool-call", "request:tool-return", "request:user-prompt"],
        f"the turn before is replayed as it happened: its text, the call, the return, then this answer ({model.shape()})",
    )
    replayed = model.replayed()
    check(
        len(replayed) == 1
        and replayed[0][0] == "ask_questionnaire"
        and [q["title"] for q in replayed[0][1]["questions"]] == ["你现在掌握到什么程度？", "想重点练哪几类？"]
        and replayed[0][2]["status"] == "sent"
        and replayed[0][2]["now"].startswith("用户已交")
        and "questionnaireId" not in replayed[0][2],
        f"the replayed call keeps its arguments; its return says the questionnaire was answered ({replayed[0][2] if replayed else None})",
    )
    rows = await rows_of(conversation_id)
    user_tool = rows[2].tool_json or {}
    check(rows[2].role == "user" and rows[2].content_text == prompt, "the user message's text is the written-out answer")
    check(
        user_tool.get("type") == "questionnaire_answer"
        and user_tool.get("questions") == card["questions"]
        and user_tool.get("answers") == {"q1": ["选项乙"], "q2": ["选项甲", "旋转数组"]},
        "the user message's tool carries the questions and the answers",
    )
    listed = await messages_of(client, conversation_id)
    check(listed[1]["tool"]["status"] == "answered", "GET messages: the card is answered")
    check(listed[2]["tool"]["type"] == "questionnaire_answer", "GET messages: the answer message carries its tool")

    section("3. refusals before any stream")
    status, _, _, body = await post_chat(client, {"conversationId": conversation_id, "questionnaireAnswer": answer})
    check(status == 409 and body["detail"] == "questionnaire_closed", f"answering again: {status} {body}")
    forged = {"questionnaireId": str(uuid.uuid4()), "answers": {"q1": ["x"]}}
    status, _, _, body = await post_chat(client, {"conversationId": conversation_id, "questionnaireAnswer": forged})
    check(status == 404 and body["detail"] == "questionnaire_not_found", f"unknown questionnaire: {status} {body}")
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(id=uuid.uuid4(), email=None)
    status, _, _, body = await post_chat(client, {"conversationId": conversation_id, "questionnaireAnswer": answer})
    app.dependency_overrides[get_current_user] = lambda: user
    check(status == 404 and body["detail"] == "conversation_not_found", f"someone else's conversation: {status} {body}")

    section("4. asking without a word: the fallback sentence")
    model.queue([ask("要几道题？")])
    status, _, stream, _ = await post_chat(client, {"conversationId": conversation_id, "messages": [{"role": "user", "content": "再来一组"}]})
    check(events(stream) == ["tool", "usage", "delta", "done"], f"events: {events(stream)}")
    check(stream[2][1]["text"] == FALLBACK, "the fallback sentence is sent as a delta")
    second = tool_of(stream)
    rows = await rows_of(conversation_id)
    check(rows[-1].content_text == FALLBACK and rows[-1].tool_json == second, "written with the fallback sentence and the card")
    check((rows[-1].tool_log_json or {}).get("silent") is True, "the tool record says the model itself said nothing")

    status, _, _, body = await post_chat(
        client, {"conversationId": conversation_id, "questionnaireAnswer": {"questionnaireId": second["questionnaireId"], "answers": {"q9": ["x"]}}}
    )
    check(status == 422 and body["detail"] == "invalid_questionnaire_answer", f"unknown question id: {status} {body}")

    section("5. typing instead of answering: the questionnaire closes, and the model is told so once")
    listed = await messages_of(client, conversation_id)
    check([m["tool"]["status"] for m in listed if m["tool"] and m["tool"]["type"] == "questionnaire"] == ["answered", "open"], "before typing: the last message is the questionnaire, open")
    model.queue(["好，先回答你这个。"])
    status, _, stream, _ = await post_chat(client, {"conversationId": conversation_id, "messages": [{"role": "user", "content": "等等，先问个别的"}]})
    instructions = model.last_instructions()
    check(status == 200 and CLOSED_NOTE in instructions and "已经关闭，不能再交了" in instructions, "the instructions say the questionnaire was typed past and is closed")
    check("随时可以交" not in instructions and "要几道题？" not in instructions, "nothing says it can still be answered; its questions are not repeated")
    replayed = model.replayed()
    check(
        [r[2].get("now", "")[:3] for r in replayed] == ["用户已", "已关闭"]
        and replayed[-1][1]["questions"][0]["title"] == "要几道题？",
        f"the replayed call keeps its questions; its return counts this turn's message: closed ({[r[2].get('now') for r in replayed]})",
    )
    shape = model.shape()
    check(
        shape[-3:] == ["response:tool-call", "request:tool-return", "request:user-prompt"] and FALLBACK not in str(model.seen[-1][0]),
        "the silent turn is replayed without the fallback sentence",
    )
    listed = await messages_of(client, conversation_id)
    check([m["tool"]["status"] for m in listed if m["tool"] and m["tool"]["type"] == "questionnaire"] == ["answered", "closed"], "GET messages: it is closed")
    status, _, _, body = await post_chat(
        client, {"conversationId": conversation_id, "questionnaireAnswer": {"questionnaireId": second["questionnaireId"], "answers": {"q1": ["选项甲"]}}}
    )
    check(status == 409 and body["detail"] == "questionnaire_closed", f"answering it after typing: {status} {body}")
    model.queue(["好的。"])
    await post_chat(client, {"conversationId": conversation_id, "messages": [{"role": "user", "content": "还有一个问题"}]})
    check(CLOSED_NOTE not in model.last_instructions(), "the turn after: no note any more")
    check([r[2].get("now", "")[:3] for r in model.replayed()] == ["用户已", "已关闭"], "the state is in the replayed return only")

    section("6. a new questionnaire after typing: answered, closed, open")
    model.queue(["换个问法。", ask("每次练多久？")])
    status, _, stream, _ = await post_chat(client, {"conversationId": conversation_id, "messages": [{"role": "user", "content": "换几个问题吧"}]})
    third = tool_of(stream)
    check(CLOSED_NOTE not in model.last_instructions(), "no note: the last message was not a questionnaire")
    listed = await messages_of(client, conversation_id)
    statuses = [m["tool"]["status"] for m in listed if m["tool"] and m["tool"]["type"] == "questionnaire"]
    check(statuses == ["answered", "closed", "open"], f"statuses: {statuses}")
    status, _, _, body = await post_chat(
        client, {"conversationId": conversation_id, "questionnaireAnswer": {"questionnaireId": second["questionnaireId"], "answers": {"q1": ["选项甲"]}}}
    )
    check(status == 409 and body["detail"] == "questionnaire_closed", f"answering the closed one: {status} {body}")
    check(third["questionnaireId"] != second["questionnaireId"], "the new one has its own id")

    section("6b. a typed turn that fails before its first character closes nothing")
    model.queue(RuntimeError("scripted failure before any output"))
    status, _, stream, _ = await post_chat(client, {"conversationId": conversation_id, "messages": [{"role": "user", "content": "先不答"}]})
    check(status == 200 and events(stream) == ["error"], f"the turn ends with an error and nothing else ({events(stream)})")
    check(CLOSED_NOTE in model.last_instructions(), "that turn was told the questionnaire closes")
    listed = await messages_of(client, conversation_id)
    statuses = [m["tool"]["status"] for m in listed if m["tool"] and m["tool"]["type"] == "questionnaire"]
    check(statuses == ["answered", "closed", "open"] and listed[-1]["tool"]["questionnaireId"] == third["questionnaireId"], f"nothing was written: it is still the last message, open ({statuses})")
    model.queue(["收到。"])
    status, _, stream, body = await post_chat(
        client, {"conversationId": conversation_id, "questionnaireAnswer": {"questionnaireId": third["questionnaireId"], "answers": {"q1": ["选项甲"]}}}
    )
    check(status == 200 and events(stream)[-1] == "done", f"and it can be answered: {status} {body or ''}")
    states = [r[2].get("now", "")[:3] for r in model.replayed()]
    check(states == ["用户已", "已关闭", "用户已"], f"the replayed returns: answered, closed, answered ({states})")

    section("7. a stop right after the card still keeps the turn")
    model.queue([ask("还想加点什么？")])
    async with AsyncSessionLocal() as db:
        context = await prepare_turn(
            db,
            ChatRequest(conversation_id=uuid.UUID(conversation_id), messages=[{"role": "user", "content": "最后问一个"}]),  # type: ignore[list-item]
            user,
        )
    assert context is not None
    stream_gen = stream_turn(context)
    async for chunk in stream_gen:
        if chunk.kind == "tool":
            break
    await stream_gen.aclose()
    await drain_protected_writes()
    rows = await rows_of(conversation_id)
    check(rows[-1].role == "assistant" and rows[-1].content_text == FALLBACK and (rows[-1].tool_json or {}).get("type") == "questionnaire", "written with the fallback sentence and the card")
    stopped = rows[-1].tool_log_json or {}
    check(
        rows[-1].raw_parts_json is None and [c["tool"] for c in stopped.get("calls", [])] == ["ask_questionnaire"] and stopped.get("silent") is True,
        "the stopped turn has no serialized turn, and still has its tool record",
    )
    model.queue(["好的。"])
    await post_chat(client, {"conversationId": conversation_id, "messages": [{"role": "user", "content": "继续"}]})
    check(model.replayed()[-1][1]["questions"][0]["title"] == "还想加点什么？", "the stopped turn's call is replayed on the next turn")
    check(CLOSED_NOTE in model.last_instructions() and model.replayed()[-1][2]["now"].startswith("已关闭"), "typed past it: told once, replayed as closed")

    section("8. the switch off: ordinary chat has no questionnaire tool")
    settings.chat_questionnaire_enabled = False
    model.queue(["普通回答。"])
    status, other_id, stream, _ = await post_chat(client, {"messages": [{"role": "user", "content": "你好"}]})
    if other_id:
        created.append(other_id)
    check(status == 200 and "ask_questionnaire" not in model.last_tool_names(), f"tools: {model.last_tool_names()}")
    settings.chat_questionnaire_enabled = True
    model.queue(["普通回答。"])
    await post_chat(client, {"conversationId": other_id, "messages": [{"role": "user", "content": "再问一句"}]})
    check("ask_questionnaire" in model.last_tool_names(), "switched on: the tool is there")
    check(model.shape() == ["request:user-prompt", "response:text", "request:user-prompt"], "a conversation without tool calls reaches the model as text only, as before")


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", required=True, type=uuid.UUID)
    args = parser.parse_args()
    sys.stdout.reconfigure(line_buffering=True)  # type: ignore[union-attr]
    async with AsyncSessionLocal() as db:
        if await db.get(Profile, args.user_id) is None:
            print("refusing: no profile with that id")
            return 2
    user = CurrentUser(id=args.user_id, email=None)
    model = Model()
    model.install()
    settings.chat_questionnaire_enabled = True
    app.dependency_overrides[get_current_user] = lambda: user
    created: list[str] = []
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://smoke", timeout=60) as client:
            await scenario(client, model, user, created)
    finally:
        app.dependency_overrides.clear()
        await drain_protected_writes()
        async with AsyncSessionLocal() as db:
            if created:
                await db.execute(delete(AiConversation).where(AiConversation.id.in_([uuid.UUID(c) for c in created])))
            await db.commit()
        print(f"\ncleanup: {len(created)} conversations removed")
        await engine.dispose()
    if FAILURES:
        print(f"SMOKE FAILED: {len(FAILURES)}")
        for label in FAILURES:
            print(f"  - {label}")
        return 1
    print("ALL PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
