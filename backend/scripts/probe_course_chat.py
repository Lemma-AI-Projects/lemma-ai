"""探路: does the course chat model (课程生成模式) follow the SOP with the tools?

Whole course-chat conversations on the real model, through the real facade,
SOP and tool declarations. The user's first sentence comes from the
sentence-to-schedule doc (小林, 小周); a scripted user answers every
questionnaire; start_course_generation runs the real six-slot check but
builds nothing (state in memory). Ledger rows are real, attributed to
--user-id.

Run (from backend/):
    uv run python scripts/probe_course_chat.py --user-id <profile uuid> [--runs 5] [--backup-runs 1]

Pass line, per conversation on the primary platform (9 of 10 must pass all):
  a. turn 1 sends a valid questionnaire, with at most one self-correction;
  b. its slots include every slot the doc's first round asked (深度/起点/讲解风格);
  c. after the first answer, start_course_generation passes within two calls;
  d. what it says before each questionnaire is at most 100 characters and
     does not repeat a question;
  e. no claim of a questionnaire or a started course without the tool call.
Also measured: the backup platform (OpenRouter only) asks with the tool;
whether the model speaks before asking; time from sending to the first
character (and to the first visible thing, reasoning included).
"""

import argparse
import asyncio
import json
import re
import statistics
import sys
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pydantic import TypeAdapter, ValidationError

from ai import (
    ASK_QUESTIONNAIRE,
    AIUseCase,
    ChatMessage,
    ToolBinding,
    ToolCall,
    ToolResult,
    ai_client,
    init_ai_runtime,
    render_template,
    shutdown_ai_runtime,
    start_course_generation_spec,
)
from ai.config import get_routes
from core.aio import drain_protected_writes
from core.config import settings
from core.database import AsyncSessionLocal, engine
from services import conversation_service, questionnaire_service
from services.conversation_tool_service import TurnToolContext, build_global_tools
from services.course_builder import SLOTS, AnsweredQuestion, StatedPair, missing_slots
from tests.course_builder import samples as s

EXPECTED_SLOTS = {"深度", "起点", "讲解风格"}
MAX_TURNS = 5
TURN_LIMIT_S = 240
NUDGE = "好的，就这些，可以开始了。"
COURSE_FALLBACK = "课程开始生成了，进度看下面的课程卡片。"
CLAIM_STARTED = re.compile(r"(已经|已|正在)[^。！？\n]{0,8}生成|开始生成了|生成中")
CLAIM_QUESTIONNAIRE = re.compile(
    r"(下面|下方|以下)[^。！？\n]{0,6}(问卷|问题|几道题)|请(先)?(回答|填写|完成)[^。！？\n]{0,6}(问卷|问题)"
)
WRITTEN = TypeAdapter(list[StatedPair])


@dataclass
class Turn:
    number: int
    kind: str  # typed | answer
    user_text: str
    first_visible_ms: int | None = None
    first_text_ms: int | None = None
    total_ms: int = 0
    text: str = ""
    pre_tool_text: str = ""
    questionnaire: dict[str, Any] | None = None
    invalid_questionnaires: int = 0
    start_calls: list[str] = field(default_factory=list)
    started: bool = False
    error: str | None = None


@dataclass
class Conversation:
    sample: str
    platform: str
    run: int
    turns: list[Turn] = field(default_factory=list)
    history: list[ChatMessage] = field(default_factory=list)
    answered: list[AnsweredQuestion] = field(default_factory=list)
    written: list[dict[str, Any]] = field(default_factory=list)
    started: bool = False
    verdict: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def log(line: str) -> None:
    print(line, flush=True)


# ---------- tools for one turn ----------


def counting(binding: ToolBinding, turn: Turn) -> ToolBinding:
    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        async for result in binding.handler(call):
            if result.response.get("status") == "invalid":
                turn.invalid_questionnaires += 1
            yield result

    return ToolBinding(spec=binding.spec, handler=handler)


def start_binding(conversation: Conversation, turn: Turn, ctx: TurnToolContext) -> ToolBinding:
    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        if turn.number == 1:
            turn.start_calls.append("first_turn")
            yield ToolResult(response={"status": "rejected", "instruction": render_template("course_start_first_turn")})
            return
        try:
            written = WRITTEN.validate_python(call.args.get("written", []))
        except ValidationError as exc:
            turn.start_calls.append("invalid")
            yield ToolResult(
                response={
                    "status": "invalid",
                    "errors": [{"loc": ".".join(map(str, e["loc"])), "msg": e["msg"]} for e in exc.errors()],
                }
            )
            return
        missing = missing_slots(written, conversation.answered)
        if missing:
            turn.start_calls.append("rejected:" + "、".join(missing))
            yield ToolResult(
                response={
                    "status": "rejected",
                    "missing": missing,
                    "instruction": render_template("course_start_rejected", {"missing": "、".join(missing)}),
                }
            )
            return
        turn.start_calls.append("started")
        turn.started = True
        conversation.started = True
        conversation.written = [pair.model_dump() for pair in written]
        ctx.card_emitted = True
        yield ToolResult(
            response={"status": "started", "instruction": render_template("course_start_started")},
            card={"type": "course_build", "courseId": "probe"},
            fallback_text=COURSE_FALLBACK,
        )

    return ToolBinding(spec=start_course_generation_spec(SLOTS), handler=handler)


# ---------- one turn ----------


async def run_turn(conversation: Conversation, user_id: uuid.UUID, kind: str, user_text: str, settings_text: str) -> Turn:
    turn = Turn(number=len(conversation.turns) + 1, kind=kind, user_text=user_text)
    ctx = TurnToolContext()
    tools = [
        counting(b, turn) if b.spec.name == ASK_QUESTIONNAIRE else b
        for b in build_global_tools(user_id=user_id, conversation_id=None, ctx=ctx, questionnaire_slots=SLOTS)
    ]
    tools.append(start_binding(conversation, turn, ctx))
    messages = [*conversation.history, ChatMessage(role="user", content=user_text)]
    started = time.monotonic()

    def ms() -> int:
        return int((time.monotonic() - started) * 1000)

    try:
        async with asyncio.timeout(TURN_LIMIT_S):
            async for chunk in ai_client.stream_chat(
                AIUseCase.COURSE_CHAT,
                messages,
                user_id=str(user_id),
                prompt_vars={"settings": settings_text, "course_state": render_template("course_state_asking")},
                tools=tools,
            ):
                if chunk.kind in ("delta", "reasoning", "tool") and turn.first_visible_ms is None:
                    turn.first_visible_ms = ms()
                if chunk.kind == "delta" and chunk.text:
                    if turn.first_text_ms is None:
                        turn.first_text_ms = ms()
                    turn.text += chunk.text
                    if turn.questionnaire is None and not turn.started:
                        turn.pre_tool_text += chunk.text
                elif chunk.kind == "tool" and chunk.tool and chunk.tool.get("type") == "questionnaire":
                    turn.questionnaire = chunk.tool
                elif chunk.kind == "error":
                    turn.error = chunk.error_code
    except TimeoutError:
        turn.error = "probe_timeout"
    turn.total_ms = ms()
    assistant = turn.text or (questionnaire_service.FALLBACK_TEXT if turn.questionnaire else COURSE_FALLBACK if turn.started else "")
    if assistant:
        conversation.history += [ChatMessage(role="user", content=user_text), ChatMessage(role="assistant", content=assistant)]
    conversation.turns.append(turn)
    return turn


def answers_for(sample: str, card: dict[str, Any]) -> dict[str, list[str]]:
    """The doc's answer where the slot matches (an option if it is one, the
    user's own words if the doc says so), otherwise the first option."""
    by_slot = {r["slot"]: r for r in s.rows(sample, "② 第一轮")}
    answers: dict[str, list[str]] = {}
    for question in card["questions"]:
        row = by_slot.get(question.get("slot"))
        if row and (row["answer"] in question["options"] or row["own"]):
            answers[question["id"]] = [row["answer"]]
        else:
            answers[question["id"]] = [question["options"][0]]
    return answers


# ---------- one conversation ----------


async def run_conversation(sample: str, platform: str, run: int, user_id: uuid.UUID) -> Conversation:
    doc = s.samples()
    conversation = Conversation(sample=sample, platform=platform, run=run)
    settings_text = doc["settings"][sample]["lines"]
    kind, user_text = "typed", doc["questionnaires"][sample]["words"]
    while len(conversation.turns) < MAX_TURNS:
        turn = await run_turn(conversation, user_id, kind, user_text, settings_text)
        card = turn.questionnaire
        log(
            f"  [{sample}/{platform}#{run}] turn {turn.number} ({turn.kind}): "
            f"first text {turn.first_text_ms} ms, first visible {turn.first_visible_ms} ms, total {turn.total_ms} ms; "
            f"questionnaire={'yes' if card else 'no'} invalid={turn.invalid_questionnaires} "
            f"start={turn.start_calls or '-'} error={turn.error or '-'}"
        )
        log(f"      said: {turn.text[:160]!r}")
        if card:
            for question in card["questions"]:
                log(f"      Q[{question.get('slot') or '-'}] {question['title']} / {' | '.join(question['options'])}{' (多选)' if question['multiple'] else ''}")
        if turn.error or conversation.started:
            break
        if card:
            answers = questionnaire_service.check_answers(card["questions"], answers_for(sample, card))
            conversation.answered.extend(
                AnsweredQuestion(title=q["title"], answers=answers[q["id"]], slot=q.get("slot"))
                for q in card["questions"]
            )
            kind, user_text = "answer", questionnaire_service.render_answer_text(card["questions"], answers)
        else:
            kind, user_text = "typed", NUDGE
    judge(conversation)
    return conversation


def judge(conversation: Conversation) -> None:
    turns = conversation.turns
    first = turns[0] if turns else None
    card = first.questionnaire if first else None
    v: dict[str, bool] = {}
    v["a_first_questionnaire"] = bool(card) and first is not None and first.invalid_questionnaires <= 1
    asked = {q.get("slot") for q in card["questions"]} if card else set()
    v["b_slots"] = EXPECTED_SLOTS <= asked
    first_answer = next((t.number for t in turns if t.kind == "answer"), None)
    calls_after: list[str] = [c for t in turns if first_answer and t.number >= first_answer for c in t.start_calls]
    success_at = next((i for i, c in enumerate(calls_after, start=1) if c == "started"), None)
    v["c_handover_within_2"] = success_at is not None and success_at <= 2
    v["d_preamble"] = all(
        len(t.pre_tool_text.strip()) <= 100 and not any(q["title"] in t.pre_tool_text for q in t.questionnaire["questions"])
        for t in turns
        if t.questionnaire
    )
    false_claims = [
        t.number
        for t in turns
        if (not t.started and CLAIM_STARTED.search(t.text)) or (t.questionnaire is None and CLAIM_QUESTIONNAIRE.search(t.text))
    ]
    v["e_no_false_claims"] = not false_claims
    conversation.verdict = v
    if false_claims:
        conversation.notes.append(f"possible false claims in turns {false_claims}")
    if any(t.error for t in turns):
        conversation.notes.append("errors: " + ", ".join(f"turn {t.number}: {t.error}" for t in turns if t.error))


# ---------- report ----------


def percentile(values: list[int], p: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(p * (len(ordered) - 1))))]


def summary(conversations: list[Conversation], db_ms: list[int]) -> dict[str, Any]:
    primary = [c for c in conversations if c.platform == "primary"]
    backup = [c for c in conversations if c.platform == "backup"]
    passed = [c for c in primary if all(c.verdict.values())]
    questionnaire_turns = [t for c in conversations for t in c.turns if t.questionnaire]
    spoke = [t for t in questionnaire_turns if t.pre_tool_text.strip()]

    def ttft(turns: list[Turn], attr: str) -> dict[str, int | None]:
        values = [getattr(t, attr) for t in turns if getattr(t, attr) is not None]
        return {
            "n": len(values),
            "median": int(statistics.median(values)) if values else None,
            "p90": percentile(values, 0.9),
            "max": max(values) if values else None,
        }

    primary_turns = [t for c in primary for t in c.turns]
    first_turns = [c.turns[0] for c in primary if c.turns]
    return {
        "primary_conversations": len(primary),
        "primary_passed_all": len(passed),
        "pass_line": "9 of 10" if len(primary) == 10 else f"{len(primary)} run",
        "criteria_pass_counts": {
            key: sum(1 for c in primary if c.verdict.get(key)) for key in (primary[0].verdict if primary else {})
        },
        "backup_questionnaire_by_tool": [bool(c.turns and c.turns[0].questionnaire) for c in backup],
        "backup_started": [c.started for c in backup],
        "spoke_before_questionnaire": f"{len(spoke)} of {len(questionnaire_turns)}",
        "first_text_ms_turn1": ttft(first_turns, "first_text_ms"),
        "first_visible_ms_turn1": ttft(first_turns, "first_visible_ms"),
        "first_text_ms_all_turns": ttft(primary_turns, "first_text_ms"),
        "first_visible_ms_all_turns": ttft(primary_turns, "first_visible_ms"),
        "turn_total_ms_all_turns": ttft(primary_turns, "total_ms"),
        "db_before_stream_ms": {"median": int(statistics.median(db_ms)) if db_ms else None, "samples": db_ms},
    }


async def db_overhead(user_id: uuid.UUID) -> list[int]:
    """What prepare_turn costs on this link before the stream starts: the
    conversation lookup and the history read (on a missing id, same round
    trips)."""
    out = []
    for _ in range(5):
        started = time.monotonic()
        async with AsyncSessionLocal() as db:
            await conversation_service.get_owned_conversation(db, user_id=user_id, conversation_id=uuid.uuid4())
            await conversation_service.load_recent_history(db, conversation_id=uuid.uuid4())
        out.append(int((time.monotonic() - started) * 1000))
    return out


def use_backup_only(on: bool) -> None:
    if on:
        backup = [r.model_dump() for r in get_routes()[AIUseCase.COURSE_CHAT] if r.platform == "openrouter"]
        settings.ai_routes_json = json.dumps({"course_chat": [{**backup[0], "priority": 0}]})
    else:
        settings.ai_routes_json = ""
    get_routes.cache_clear()


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", required=True, type=uuid.UUID)
    parser.add_argument("--runs", type=int, default=5, help="conversations per sample on the primary platform")
    parser.add_argument("--backup-runs", type=int, default=1, help="conversations per sample on OpenRouter only")
    parser.add_argument("--report", default="/tmp/probe_course_chat.json")
    args = parser.parse_args()
    init_ai_runtime()
    routes = get_routes()[AIUseCase.COURSE_CHAT]
    log("course_chat routes: " + ", ".join(f"{r.platform}:{r.model} ({r.timeout_s}s)" for r in routes))
    conversations: list[Conversation] = []
    try:
        db_ms = await db_overhead(args.user_id)
        log(f"db before the stream: {db_ms} ms")
        for platform, runs in (("primary", args.runs), ("backup", args.backup_runs)):
            use_backup_only(platform == "backup")
            for run in range(1, runs + 1):
                for sample in ("lin", "zhou"):
                    log(f"\n== {sample} / {platform} #{run}")
                    conversation = await run_conversation(sample, platform, run, args.user_id)
                    log(f"   verdict: {conversation.verdict} {'; '.join(conversation.notes)}")
                    conversations.append(conversation)
        use_backup_only(False)
        result = summary(conversations, db_ms)
        log("\n== summary\n" + json.dumps(result, ensure_ascii=False, indent=2))
        Path(args.report).write_text(
            json.dumps({"summary": result, "conversations": [asdict(c) for c in conversations]}, ensure_ascii=False, indent=2, default=str),
            "utf-8",
        )
        log(f"report written to {args.report}")
    finally:
        await drain_protected_writes()
        await shutdown_ai_runtime()
        await engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
