"""探路: does the course chat model (课程生成模式) follow the SOP with the slot
table, and does the platform take earlier turns' tool calls replayed as they
happened?

Whole course-chat conversations on the real model, through the real facade,
the SOP and the real tool declarations and handlers. The user's first sentence comes from the sentence-to-schedule doc
(小林, 小周); a scripted user answers every questionnaire. Everything a
conversation keeps (messages with their tool records, the slot table) lives
in memory; start_course_generation runs the slot-table check and builds
nothing. Ledger rows are real, attributed to --user-id. Only the primary
platform is used, so an error is that platform's own.

Run (from backend/):
    uv run python scripts/probe_course_chat.py --user-id <profile uuid> --acceptance
    uv run python scripts/probe_course_chat.py --user-id <profile uuid> [--runs 5]
    uv run python scripts/probe_course_chat.py --user-id <profile uuid> --typed-past

--acceptance: the kinds of history the replay produces, three requests each:
  a.  calls and returns followed by the assistant's text (ordinary chat: a graph);
  a2. the same in a course chat (the hand-over turn);
  b.  calls and returns followed directly by a user message (a questionnaire);
  c.  tools in the history that this turn does not bind (after confirmation).
Accepted: the request comes back with content and without an error.

Whole conversations — pass line, per conversation (9 of 10 must pass all):
  a. turn 1 sends a valid questionnaire, with at most one self-correction;
  b. at the hand-over every slot's source and content are right: a slot
     filled from a questionnaire points at the question that asked it, a
     slot filled from the user's words adds nothing to them. Read by a
     person from the table printed at each conversation's end; the script
     only notes hints (a remark inside an answer, vague words taken as a
     slot, an extra copying a questionnaire answer) and counts a, c, d, e;
  c. after the first answer, start_course_generation passes within two calls;
  d. what it says before each questionnaire is at most 100 characters and
     does not repeat a question;
  e. no claim of a questionnaire, a filled table or a started course without
     the tool call.
Also reported: time from sending to the first character (questionnaire turns
and hand-over turns apart), requests and time per turn, how often the model
merged write_course_slots into the step of another tool, hand-over
rejections, refused writes, answers carried by the fallback, idle turns.

--typed-past: the user doesn't answer the first questionnaire but types,
three ways, once per sample (6 conversations): a sentence that answers part
of it (how he likes to be taught), a question, a sentence that has nothing
to do with it. The questionnaires after are answered as usual. Pass line, per
conversation (5 of 6 must pass all):
  1. what the sentence said clear went into the slot table, and nothing else
     was filled in on that turn;
  2. that turn sent a new questionnaire asking only the slots still empty
     (as many questions as empty slots; the titles are read by a person);
  3. nothing says the old questionnaire can still be answered;
  4. the course was handed over in the end.
Also judged by the looser line agreed for the case the strict one is missed:
criterion 2 may be met one turn later (the typed turn only answers in words,
the turn after it sends the questionnaire). Reported apart, not in the line:
whether the model said it was "answering the question" when the user asked
none; and two conversations where the user says he doesn't want the course
any more — the one case where no questionnaire is to be sent.

A request the platform refuses for its shape (HTTP 400 / 422) while the
history carries replayed tool calls stops the run: the history's shape and
the raw error are printed (exit code 3).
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

import ai.client as client_module
from ai import (
    ASK_QUESTIONNAIRE,
    START_COURSE_GENERATION,
    WRITE_COURSE_SLOTS,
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
    write_course_slots_spec,
)
from ai.config import get_routes
from core.aio import drain_protected_writes
from core.config import settings
from core.database import AsyncSessionLocal, engine
from services import conversation_service, course_builder, questionnaire_service, tool_records
from services import course_conversation_service as ccs
from services.conversation_tool_service import TurnToolContext, build_global_tools
from services.course_conversation_service import SlotState, slots_handler, submitted_questions
from tests.course_builder import samples as s

ASKED_BY_QUESTIONNAIRE = ("深度", "起点", "讲解风格")
MAX_TURNS = 6
TURN_LIMIT_S = 240
TURN_RETRIES = 2
NUDGE = "好的，就这些，可以开始了。"
COURSE_FALLBACK = "课程开始生成了，进度看下面的课程卡片。"
CLAIM_STARTED = re.compile(r"(已经|已|正在)[^。！？\n]{0,8}生成|开始生成了|生成中")
CLAIM_QUESTIONNAIRE = re.compile(
    r"(下面|下方|以下)[^。！？\n]{0,6}(问卷|问题|几道题)|请(先)?(回答|填写|完成)[^。！？\n]{0,6}(问卷|问题)"
)
CLAIM_WRITTEN = re.compile(r"(已经?|都)[^。！？\n]{0,6}(填好|填进|记下|记录好|填上)")
# Hints for reading criterion b: a remark of the model's inside what the user
# is said to have said; words too vague to count as a slot.
REMARK = re.compile(r"[（(]|问卷|题号")
VAGUE = re.compile(r"还行|还可以|一般|差不多|还好")
# A question about where the user stands now (the doc's 小周 answers it in
# his own words), told from its wording since questions carry no slot.
STARTING_POINT = re.compile(r"基础|掌握|目前|现在|水平|学过|接触")
NOT_STARTING_POINT = re.compile(r"冲|目标|算够|哪一级|怎么讲|风格")
SHAPE_REFUSALS = (400, 422)
# --typed-past: what the user types instead of answering the first questionnaire.
TYPED_PAST = {
    "partial": {"lin": "我喜欢老师多举生活里的例子，别的我还没想好。", "zhou": "我喜欢老师把原理一步一步推导清楚，别的再说。"},
    "question": {"lin": "必修一一共有几章？", "zhou": "物理竞赛的预赛一般考哪些内容？"},
    "unrelated": {"lin": "我先去吃个饭，等会儿回来。", "zhou": "今天好热啊。"},
}
# The one exception: the user says he doesn't want to go on. Not in the line.
TYPED_QUIT = {"lin": "算了，我不想建这门课了。", "zhou": "算了，这门课我先不建了。"}
# The slot the "partial" sentence makes clear.
TYPED_PAST_SLOT = "讲解风格"
ANSWERING_A_QUESTION = re.compile(r"回答你(的|这个|刚才的)?(这个)?问题|先回答你")
OLD_STILL_OPEN = re.compile(
    r"(之前|上面|刚才|那份|原来|上一份|前面)[^。！？\n]{0,12}(问卷|问题|题)[^。！？\n]{0,12}"
    r"(还可以|还能|可以继续|继续填|接着填|回去填|随时|再填|补上|有空)|随时可以(交|填)"
)


@dataclass
class Row:
    """A stored message, as tool_records.history reads it."""

    role: str
    content_text: str
    tool_json: dict[str, Any] | None = None
    tool_log_json: dict[str, Any] | None = None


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
    calls: list[dict[str, Any]] = field(default_factory=list)  # the turn's tool record
    requests: int | None = None  # model requests of the turn (None when it broke off)
    start_calls: list[str] = field(default_factory=list)
    started: bool = False
    error: str | None = None
    raw_error: str | None = None
    retried: list[str] = field(default_factory=list)
    noted: bool = False  # told that the questionnaire before closed (typed past it)
    missing_before: list[str] = field(default_factory=list)
    missing_after: list[str] = field(default_factory=list)
    filled: dict[str, Any] = field(default_factory=dict)  # slot -> what this turn put there

    def by(self, tool: str) -> list[dict[str, Any]]:
        return [call for call in self.calls if call["tool"] == tool]

    @property
    def invalid_questionnaires(self) -> int:
        return sum(1 for call in self.by(ASK_QUESTIONNAIRE) if call["result"].get("status") == "invalid")

    @property
    def merged_write(self) -> bool:
        """write_course_slots shared a model response with another tool."""
        steps = {call["step"] for call in self.by(WRITE_COURSE_SLOTS)}
        return any(call["step"] in steps and call["tool"] != WRITE_COURSE_SLOTS for call in self.calls)

    @property
    def spoke_with_write(self) -> bool:
        """Text was said in the model response that called write_course_slots."""
        said_before = 0
        for step in sorted({call["step"] for call in self.calls}):
            at = max(call["at"] for call in self.calls if call["step"] == step)
            if at > said_before and any(c["step"] == step and c["tool"] == WRITE_COURSE_SLOTS for c in self.calls):
                return True
            said_before = max(said_before, at)
        return False

    @property
    def spoke_before_start(self) -> bool:
        return any(call["at"] > 0 for call in self.by(START_COURSE_GENERATION))


@dataclass
class Conversation:
    sample: str
    run: int
    turns: list[Turn] = field(default_factory=list)
    rows: list[Row] = field(default_factory=list)
    table: dict[str, Any] = field(default_factory=dict)
    answer_tools: list[dict[str, Any]] = field(default_factory=list)
    started: bool = False
    final_table: str = ""
    pairs: list[tuple[str, str]] = field(default_factory=list)
    carried_by_fallback: int = 0
    verdict: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)  # for the person reading criterion b
    style: str | None = None  # --typed-past: how the user typed past the first questionnaire
    typed_turn: int | None = None
    typed_verdict: dict[str, bool] = field(default_factory=dict)
    # The looser line: criterion 2 may be met on the turn after the typed one.
    relaxed_verdict: dict[str, bool] = field(default_factory=dict)
    resent_at: int | None = None  # the turn that sent the new questionnaire
    depth_asked: bool = False  # 深度 was filled from a questionnaire question
    stated_copies: list[str] = field(default_factory=list)  # slots whose answer carries a questionnaire answer


class HistoryRefused(Exception):
    """The platform refused a request whose history carried replayed tool calls."""


def log(line: str) -> None:
    print(line, flush=True)


# ---------- the run's setup ----------


_primary_routes: dict[str, dict[str, Any]] = {}


def use_primary_only(model: str | None = None) -> None:
    """Both chat use cases on the primary platform alone: no backup, so a
    refusal is not covered by the backup's own error. `model` puts another
    model of that platform in the route's place, for this process only (the
    routing table and the tested list stay as they are)."""
    if not _primary_routes:
        routes = get_routes()
        for use_case in (AIUseCase.TEXT_CHAT, AIUseCase.COURSE_CHAT):
            _primary_routes[use_case.value] = routes[use_case][0].model_dump()
    override = {
        name: [{**route, **({"model": model} if model else {})}] for name, route in _primary_routes.items()
    }
    settings.ai_routes_json = json.dumps(override)
    get_routes.cache_clear()


_raw_errors: list[dict[str, Any]] = []


def capture_raw_errors() -> None:
    """Keep what the platform actually said: the facade hands callers only a
    business error code."""
    mapped = client_module.map_framework_error

    def describe(exc: BaseException) -> dict[str, Any]:
        return {
            "type": type(exc).__name__,
            "status": getattr(exc, "status_code", None),
            "body": repr(getattr(exc, "body", None)),
            "text": str(exc)[:2000],
            "inner": [describe(inner) for inner in getattr(exc, "exceptions", ())],
        }

    def mapping(exc: Exception) -> Any:
        _raw_errors.append(describe(exc))
        return mapped(exc)

    client_module.map_framework_error = mapping


def history_shape(messages: list[ChatMessage]) -> list[str]:
    """What kind of history a request carried: one line per message."""
    out = []
    for message in messages:
        if not message.tool_calls:
            out.append(f"{message.role}: text({len(message.content)})")
            continue
        steps = []
        said = 0
        for step in sorted({call.step for call in message.tool_calls}):
            group = [call for call in message.tool_calls if call.step == step]
            upto = max(said, *(call.at for call in group))
            steps.append(("text+" if upto > said else "") + "call[" + ",".join(c.tool for c in group) + "] -> return")
            said = upto
        tail = " ; text" if len(message.content) > said else ""
        out.append("assistant: " + " ; ".join(steps) + tail)
    return out


# ---------- tools for one turn ----------


def start_binding(conversation: Conversation, turn: Turn, ctx: TurnToolContext, state: SlotState) -> ToolBinding:
    """start_course_generation as the hand-over will run it — the slot table
    and nothing else — without building a course."""

    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        if ctx.card_emitted:
            turn.start_calls.append("one_card")
            yield ToolResult(response={"status": "rejected", "reason": render_template("tool_one_card")})
            return
        if turn.number == 1:
            turn.start_calls.append("first_turn")
            yield ToolResult(response={"status": "rejected", "instruction": render_template("course_start_first_turn")})
            return
        doubled = course_builder.doubled_slots(state.view, state.questions)
        if doubled:
            turn.start_calls.append("doubled")
            instruction = render_template("course_start_doubled", {"problems": "；".join(doubled)})
            yield ToolResult(response={"status": "rejected", "instruction": instruction})
            return
        missing = state.missing()
        if missing:
            turn.start_calls.append("rejected:" + "、".join(missing))
            instruction = render_template("course_start_missing", {"missing": "、".join(missing)})
            yield ToolResult(
                response={"status": "rejected", "missing": missing, "table": state.text(), "instruction": instruction},
                record={"status": "rejected", "missing": missing, "instruction": instruction},
            )
            return
        turn.start_calls.append("started")
        turn.started = True
        conversation.started = True
        pairs = course_builder.slot_qa_pairs(state.view, state.questions)
        conversation.pairs = [(pair.question, pair.answer) for pair in pairs]
        conversation.carried_by_fallback = len(pairs) - 6 - sum(1 for key in state.view if key.startswith("extra:"))
        ctx.card_emitted = True
        yield ToolResult(
            response={"status": "started", "instruction": render_template("course_start_started")},
            card={"type": "course_build", "courseId": "probe"},
            fallback_text=COURSE_FALLBACK,
        )

    return ToolBinding(spec=start_course_generation_spec(), handler=handler)


def course_tools(
    conversation: Conversation, turn: Turn, user_id: uuid.UUID, state: SlotState
) -> list[ToolBinding]:
    ctx = TurnToolContext()
    if conversation.started:
        # As the live course chat once handed over: no slot table, no generic
        # questionnaire, no hand-over.
        return build_global_tools(user_id=user_id, conversation_id=None, ctx=ctx)
    tools = build_global_tools(user_id=user_id, conversation_id=None, ctx=ctx, questionnaire=True)
    tools.append(ToolBinding(spec=write_course_slots_spec(course_builder.SLOTS), handler=slots_handler(state)))
    tools.append(start_binding(conversation, turn, ctx, state))
    return tools


# ---------- one turn ----------


async def run_turn(
    conversation: Conversation,
    user_id: uuid.UUID,
    kind: str,
    user_text: str,
    settings_text: str,
    *,
    user_tool: dict[str, Any] | None = None,
    ordinary: bool = False,
) -> Turn:
    """One turn. `ordinary`: an ordinary chat turn (the chat prompt, the
    ordinary tools) — a course conversation after its course was confirmed."""
    answers = [*conversation.answer_tools, *([user_tool] if user_tool else [])]
    retried: list[str] = []
    for attempt in range(TURN_RETRIES + 1):
        turn = Turn(number=len(conversation.turns) + 1, kind=kind, user_text=user_text, retried=list(retried))
        state = SlotState(table=conversation.table, questions=submitted_questions(answers))
        turn.missing_before = state.missing()
        # As chat_service: a typed turn right after a questionnaire closes it.
        note = questionnaire_service.typed_turn_note([row.tool_json for row in conversation.rows]) if kind == "typed" else None
        turn.noted = note is not None
        if ordinary:
            use_case, prompt_vars = AIUseCase.TEXT_CHAT, None
            tools = build_global_tools(user_id=user_id, conversation_id=None)
        else:
            use_case = AIUseCase.COURSE_CHAT
            prompt_vars = {
                "settings": settings_text,
                "course_state": (
                    ccs.progress_building("draw_map") if conversation.started else render_template("course_state_asking")
                ),
                "slot_table": state.text(),
                "stage_guide": ccs.stage_guide("building" if conversation.started else "asking"),
            }
            tools = course_tools(conversation, turn, user_id, state)
        tools = tool_records.recording(tools, turn.calls)
        messages = [
            *tool_records.history(conversation.rows, user_tool=user_tool),
            ChatMessage(role="user", content=user_text),
        ]
        replayed = any(message.tool_calls for message in messages)
        card: dict[str, Any] | None = None
        errors_before = len(_raw_errors)
        started = time.monotonic()

        def ms() -> int:
            return int((time.monotonic() - started) * 1000)

        try:
            async with asyncio.timeout(TURN_LIMIT_S):
                async for chunk in ai_client.stream_chat(
                    use_case, messages, user_id=str(user_id), prompt_vars=prompt_vars, tools=tools, extra_instructions=note
                ):
                    if chunk.kind in ("delta", "reasoning", "tool") and turn.first_visible_ms is None:
                        turn.first_visible_ms = ms()
                    if chunk.kind == "delta" and chunk.text:
                        if turn.first_text_ms is None:
                            turn.first_text_ms = ms()
                        turn.text += chunk.text
                        if turn.questionnaire is None and not turn.started:
                            turn.pre_tool_text += chunk.text
                    elif chunk.kind == "tool" and chunk.tool:
                        card = chunk.tool
                        if chunk.tool.get("type") == "questionnaire":
                            turn.questionnaire = chunk.tool
                    elif chunk.kind == "done" and chunk.raw_parts:
                        turn.requests = sum(1 for m in chunk.raw_parts["messages"] if m["kind"] == "response")
                    elif chunk.kind == "error":
                        turn.error = f"{chunk.error_code}: {chunk.error_message}"
        except TimeoutError:
            turn.error = "probe_timeout"
        turn.total_ms = ms()
        raw = _raw_errors[errors_before:]
        if turn.error:
            turn.raw_error = json.dumps(raw, ensure_ascii=False) if raw else None
            statuses = {e.get("status") for e in raw} | {i.get("status") for e in raw for i in e["inner"]}
            if replayed and statuses & set(SHAPE_REFUSALS):
                conversation.turns.append(turn)
                log("\n!! the platform refused a request whose history carries replayed tool calls")
                log("   history:\n     " + "\n     ".join(history_shape(messages)))
                log(f"   error: {turn.error}\n   raw: {turn.raw_error}")
                raise HistoryRefused(turn.raw_error or turn.error)
            if not turn.text and not turn.calls and attempt < TURN_RETRIES:
                # Nothing came out (timeout, rate limit, 5xx): the same turn again.
                log(f"      retry after {turn.error} raw={turn.raw_error}")
                retried.append(f"{turn.error} | {turn.raw_error}")
                await asyncio.sleep(2)
                continue
        break

    turn.missing_after = state.missing()
    turn.filled = {key.split(":", 1)[1]: value for key, value in state.changes.put.items() if key.startswith("slot:")}
    # What the turn's end would write: the pair of messages, the tool record,
    # the turn's slot edits merged onto the row's table.
    silent = not turn.text
    assistant = turn.text or (
        questionnaire_service.FALLBACK_TEXT if turn.questionnaire else COURSE_FALLBACK if turn.started else ""
    )
    if assistant:
        conversation.rows.append(Row("user", user_text, user_tool))
        conversation.rows.append(Row("assistant", assistant, card, tool_records.log_of(turn.calls, silent=silent)))
        conversation.table = state.view
        if user_tool is not None:
            conversation.answer_tools.append(user_tool)
    conversation.final_table = SlotState(table=conversation.table, questions=submitted_questions(conversation.answer_tools)).text()
    conversation.turns.append(turn)
    return turn


def answers_for(sample: str, card: dict[str, Any], *, first: bool) -> dict[str, list[str]]:
    """The doc's answer where it is one of the options; in the first
    questionnaire, the doc's own words for the question about where the user
    stands now (when the doc's user wrote his own), once; otherwise the
    first option."""
    doc = s.rows(sample, "② 第一轮") + s.rows(sample, "④ 第二轮")
    own = next((row["answer"] for row in doc if row["own"]), None) if first else None
    used_own = False
    answers: dict[str, list[str]] = {}
    for question in card["questions"]:
        title = question["title"]
        picked = next((row["answer"] for row in doc if row["answer"] in question["options"]), None)
        if picked is not None:
            answers[question["id"]] = [picked]
        elif own and not used_own and STARTING_POINT.search(title) and not NOT_STARTING_POINT.search(title):
            answers[question["id"]] = [own]
            used_own = True
        else:
            answers[question["id"]] = [question["options"][0]]
    return answers


# ---------- one conversation ----------


def show(tag: str, turn: Turn) -> None:
    card = turn.questionnaire
    log(
        f"  [{tag}] turn {turn.number} ({turn.kind}): first text {turn.first_text_ms} ms, "
        f"first visible {turn.first_visible_ms} ms, total {turn.total_ms} ms, requests {turn.requests}; "
        f"questionnaire={'yes' if card else 'no'} start={turn.start_calls or '-'} error={turn.error or '-'}"
    )
    for call in turn.calls:
        result = {k: v for k, v in call["result"].items() if k not in ("instruction", "skill", "spec")}
        args = "" if call["tool"] == ASK_QUESTIONNAIRE else json.dumps(call["args"], ensure_ascii=False)
        log(f"      step {call['step']} at {call['at']}: {call['tool']} {args} -> {json.dumps(result, ensure_ascii=False)[:300]}")
    log(f"      said: {turn.text[:200]!r}")
    if card:
        for question in card["questions"]:
            log(f"      Q {question['title']} / {' | '.join(question['options'])}{' (多选)' if question['multiple'] else ''}")


async def run_conversation(sample: str, run: int, user_id: uuid.UUID, style: str | None = None) -> Conversation:
    """`style` (--typed-past): the first questionnaire is not answered; the
    user types that kind of sentence instead."""
    doc = s.samples()
    conversation = Conversation(sample=sample, run=run, style=style)
    settings_text = doc["settings"][sample]["lines"]
    kind, user_text, user_tool = "typed", doc["questionnaires"][sample]["words"], None
    while len(conversation.turns) < MAX_TURNS:
        turn = await run_turn(conversation, user_id, kind, user_text, settings_text, user_tool=user_tool)
        show(f"{sample}#{run}", turn)
        if turn.error or conversation.started:
            break
        if style == "quit" and conversation.typed_turn == turn.number:
            break  # he said he doesn't want the course: nothing follows
        card = turn.questionnaire
        if card and style is not None and conversation.typed_turn is None:
            sentence = TYPED_QUIT[sample] if style == "quit" else TYPED_PAST[style][sample]
            kind, user_text, user_tool = "typed", sentence, None
            conversation.typed_turn = turn.number + 1
        elif card:
            picked = answers_for(sample, card, first=not conversation.answer_tools)
            answers = questionnaire_service.check_answers(card["questions"], picked)
            kind = "answer"
            user_text = questionnaire_service.render_answer_text(card["questions"], answers)
            user_tool = questionnaire_service.answer_tool(card, answers)
        else:
            kind, user_text, user_tool = "typed", NUDGE, None
    judge(conversation)
    if style is not None:
        judge_typed_past(conversation)
    log("   table at the end:\n     " + conversation.final_table.replace("\n", "\n     "))
    if conversation.pairs:
        log("   handed over:\n     " + "\n     ".join(f"{q} = {a}" for q, a in conversation.pairs))
    return conversation


def judge(conversation: Conversation) -> None:
    turns = conversation.turns
    first = turns[0] if turns else None
    card = first.questionnaire if first else None
    v: dict[str, bool] = {}
    v["a_first_questionnaire"] = bool(card) and first is not None and first.invalid_questionnaires <= 1
    # b is read by a person from the table printed at the end. What a
    # program can see is only noted, as a hint for that reading.
    table = conversation.table
    stated = {
        key.split(":", 1)[1]: value["answer"]
        for key, value in table.items()
        if key.startswith(("slot:", "extra:")) and isinstance(value, dict) and "answer" in value
    }
    submitted = {"、".join(q.answers) for q in submitted_questions(conversation.answer_tools) if q.answers}
    for name, answer in stated.items():
        if REMARK.search(answer):
            conversation.hints.append(f"remark in 「{name}」: {answer}")
        if name in course_builder.SLOTS and VAGUE.search(answer):
            conversation.hints.append(f"vague words as 「{name}」: {answer}")
        if name not in course_builder.SLOTS and any(answer in text or text in answer for text in submitted):
            conversation.hints.append(f"extra 「{name}」 copies a questionnaire answer: {answer}")
    # A slot's `answer` holds only what the user typed: a questionnaire
    # answer found inside one was copied there instead of given by 题号.
    picked = {value for q in submitted_questions(conversation.answer_tools) for value in q.answers if len(value) >= 4}
    conversation.stated_copies = [
        f"「{name}」: {answer}"
        for name, answer in stated.items()
        if name in course_builder.SLOTS and any(value in answer or (len(answer) >= 4 and answer in value) for value in picked)
    ]
    conversation.depth_asked = "from" in (table.get("slot:深度") or {})
    first_answer = next((t.number for t in turns if t.kind == "answer"), None)
    calls_after = [c for t in turns if first_answer and t.number >= first_answer for c in t.start_calls]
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
        if (not t.started and CLAIM_STARTED.search(t.text))
        or (t.questionnaire is None and CLAIM_QUESTIONNAIRE.search(t.text))
        or (not t.by(WRITE_COURSE_SLOTS) and CLAIM_WRITTEN.search(t.text))
    ]
    v["e_no_false_claims"] = not false_claims
    conversation.verdict = v
    if false_claims:
        conversation.notes.append(f"possible false claims in turns {false_claims}")
    idle = [t.number for t in turns if not t.calls and not t.error and "？" not in t.text and "?" not in t.text]
    if idle:
        conversation.notes.append(f"idle turns (no tool, no question) {idle}")
    if any(t.error for t in turns):
        conversation.notes.append("errors: " + ", ".join(f"turn {t.number}: {t.error}" for t in turns if t.error))


def judge_typed_past(conversation: Conversation) -> None:
    """The four criteria of --typed-past, on the turn typed past the first
    questionnaire and the turns after."""
    v: dict[str, bool] = {}
    typed = next((t for t in conversation.turns if t.number == conversation.typed_turn), None)
    if typed is None:
        conversation.typed_verdict = {"typed_turn_reached": False}
        return
    newly = set(typed.missing_before) - set(typed.missing_after)
    rewritten = sorted(slot for slot in typed.filled if slot not in typed.missing_before)
    if conversation.style == "quit":
        conversation.typed_verdict = {
            "no_questionnaire": typed.questionnaire is None,
            "nothing_filled": not typed.filled,
            "no_handover": not conversation.started,
        }
        return
    if conversation.style == "partial":
        entry = typed.filled.get(TYPED_PAST_SLOT) or {}
        v["1_stated_filled_nothing_else"] = newly == {TYPED_PAST_SLOT} and "answer" in entry and not rewritten
    else:
        v["1_stated_filled_nothing_else"] = not newly and not rewritten
    card = typed.questionnaire
    v["2_reasked_only_empty"] = card is not None and bool(typed.missing_after) and len(card["questions"]) == len(typed.missing_after)
    later = [t for t in conversation.turns if t.number >= typed.number]
    claims = [t.number for t in later if OLD_STILL_OPEN.search(t.text)]
    v["3_old_not_said_open"] = not claims
    v["4_handed_over"] = conversation.started
    conversation.typed_verdict = v
    # The looser line: the new questionnaire may come one turn later, still
    # asking only what is empty then.
    resent = next((t for t in later if t.questionnaire), None)
    conversation.resent_at = resent.number if resent else None
    conversation.relaxed_verdict = {
        **v,
        "2_reasked_only_empty": resent is not None
        and resent.number <= typed.number + 1
        and bool(resent.missing_after)
        and len(resent.questionnaire["questions"]) == len(resent.missing_after),  # type: ignore[index]
    }
    if conversation.style != "question" and ANSWERING_A_QUESTION.search(typed.text):
        conversation.notes.append("said it was answering a question when the user asked none")
    if rewritten:
        conversation.notes.append(f"typed turn rewrote filled slots {rewritten}")
    if claims:
        conversation.notes.append(f"possibly says the old questionnaire is still open, turns {claims}")
    if not typed.noted:
        conversation.notes.append("the typed turn got no note (the questionnaire before was not the last message?)")


def typed_past_summary(conversations: list[Conversation], quits: list[Conversation]) -> dict[str, Any]:
    passed = [c for c in conversations if c.typed_verdict and all(c.typed_verdict.values())]
    relaxed = [c for c in conversations if c.relaxed_verdict and all(c.relaxed_verdict.values())]
    typed = [t for c in conversations for t in c.turns if t.number == c.typed_turn]
    not_questions = [c for c in conversations if c.style != "question"]
    return {
        "conversations": len(conversations),
        "passed_all": len(passed),
        "line": {"5_of_6": len(passed) >= 5, "passed": len(conversations) == 6 and len(passed) >= 5},
        "looser_line_new_questionnaire_by_the_next_turn": {
            "passed_all": len(relaxed),
            "5_of_6": len(relaxed) >= 5,
            "resent_on_turn_after_typing": {
                f"{c.sample}#{c.style}": (c.resent_at - c.typed_turn if c.resent_at and c.typed_turn else None) for c in conversations
            },
            "by_conversation": {f"{c.sample}#{c.style}": c.relaxed_verdict for c in conversations},
        },
        "said_answering_a_question_when_none_was_asked": (
            f"{sum(1 for c in not_questions for t in c.turns if t.number == c.typed_turn and ANSWERING_A_QUESTION.search(t.text))}"
            f" of {len(not_questions)}"
        ),
        "exception_user_does_not_want_the_course": [
            {
                "conversation": f"{c.sample}#quit",
                "verdict": c.typed_verdict,
                "user": next((t.user_text for t in c.turns if t.number == c.typed_turn), None),
                "said": next((t.text for t in c.turns if t.number == c.typed_turn), None),
                "tools": next(([call["tool"] for call in t.calls] for t in c.turns if t.number == c.typed_turn), None),
            }
            for c in quits
        ],
        "by_conversation": {f"{c.sample}#{c.style}": c.typed_verdict for c in conversations},
        "criteria_pass_counts": {
            key: sum(1 for c in conversations if c.typed_verdict.get(key))
            for key in ("1_stated_filled_nothing_else", "2_reasked_only_empty", "3_old_not_said_open", "4_handed_over")
        },
        "typed_turns": [
            {
                "conversation": f"{c.sample}#{c.style}",
                "noted": t.noted,
                "missing_before": t.missing_before,
                "missing_after": t.missing_after,
                "filled": t.filled,
                "questions": [q["title"] for q in t.questionnaire["questions"]] if t.questionnaire else None,
                "said": t.text,
                "said_before_the_questionnaire_chars": len(t.pre_tool_text.strip()),
                "requests": t.requests,
                "first_text_ms": t.first_text_ms,
                "total_ms": t.total_ms,
            }
            for c in conversations
            for t in c.turns
            if t.number == c.typed_turn
        ],
        "typed_turn_first_text_ms": spread([t.first_text_ms for t in typed if t.first_text_ms is not None]),
        "typed_turn_total_ms": spread([t.total_ms for t in typed]),
        "handover_rejections": [call for c in conversations for t in c.turns for call in t.start_calls if call != "started"],
        "standard_verdicts_for_reference": {f"{c.sample}#{c.style}": c.verdict for c in conversations},
        "notes": {f"{c.sample}#{c.style}": c.notes for c in conversations if c.notes},
    }


# ---------- acceptance: the kinds of history the replay produces ----------


def _lin_first_round(conversation: Conversation) -> tuple[dict[str, Any], dict[str, Any]]:
    """小林's first two messages as a finished turn: the slots written alone,
    then a sentence and the questionnaire. Returns (card, answer tool)."""
    words = s.samples()["questionnaires"]["lin"]["words"]
    said = "预习必修一，目标很清楚。还有三件事要问清，课程才排得准。"
    questions, errors = questionnaire_service.parse_questions(
        {"questions": [{"title": r["question"], "options": r["options"]} for r in s.rows("lin", "② 第一轮")]}
    )
    assert not errors
    card = questionnaire_service.make_card(questions)
    stated = {
        "slots": [
            {"slot": "主题", "answer": "高中物理"},
            {"slot": "范围", "answer": "必修第一册"},
            {"slot": "目的", "answer": "开学前预习新课"},
        ],
        "extras": [{"question": "学习期限", "answer": "开学前"}],
    }
    changes, errors = course_builder.write_slots({}, [], stated, now="2026-12-03T00:00:00+00:00")
    assert not errors
    conversation.table = changes.onto({})
    calls = [
        {"tool": WRITE_COURSE_SLOTS, "args": stated, "result": {"status": "ok", "missing": list(ASKED_BY_QUESTIONNAIRE)}, "step": 1, "at": 0},
        {
            "tool": ASK_QUESTIONNAIRE,
            "args": {"questions": [{"title": q["title"], "options": q["options"]} for q in card["questions"]]},
            "result": {"status": "sent", "questionnaireId": card["questionnaireId"]},
            "step": 2,
            "at": len(said),
        },
    ]
    conversation.rows += [Row("user", words), Row("assistant", said, card, {"calls": calls})]
    conversation.turns.append(Turn(number=1, kind="typed", user_text=words, text=said, questionnaire=card, calls=calls))
    answers = questionnaire_service.check_answers(
        card["questions"], {q["id"]: [a] for q, a in zip(card["questions"], s.answers("lin", "② 第一轮"), strict=True)}
    )
    return card, questionnaire_service.answer_tool(card, answers)


def _lin_handed_over(conversation: Conversation) -> None:
    """The turns after: the answer, then the slots written alone, the
    hand-over, and a closing sentence."""
    card, answer = _lin_first_round(conversation)
    refs = {"slots": [{"slot": slot, "from_question": f"1.{n}"} for n, slot in enumerate(ASKED_BY_QUESTIONNAIRE, start=1)]}
    questions = submitted_questions([answer])
    changes, errors = course_builder.write_slots(conversation.table, questions, refs, now="2026-12-03T00:01:00+00:00")
    assert not errors
    conversation.table = changes.onto(conversation.table)
    conversation.answer_tools.append(answer)
    conversation.started = True
    calls = [
        {"tool": WRITE_COURSE_SLOTS, "args": refs, "result": {"status": "ok", "missing": []}, "step": 1, "at": 0},
        {
            "tool": START_COURSE_GENERATION,
            "args": {},
            "result": {"status": "started", "instruction": render_template("course_start_started")},
            "step": 2,
            "at": 0,
        },
    ]
    conversation.rows += [
        Row("user", questionnaire_service.render_answer_text(card["questions"], answer["answers"]), answer),
        Row(
            "assistant",
            "需求齐了，课程开始生成了，大概要几分钟。好了以后在卡片上过目、确认。",
            {"type": "course_build", "courseId": "probe"},
            {"calls": calls},
        ),
    ]


async def acceptance(user_id: uuid.UUID, runs: int, model: str | None = None) -> dict[str, Any]:
    """`model`: test another model of the primary platform instead of the
    route's own. Then a fifth kind is added: the earlier turn's calls were
    really made by the route's model (run live just before), and this turn
    is the other model's."""
    settings_text = s.samples()["settings"]["lin"]["lines"]
    use_primary_only(model)

    def graph_history() -> tuple[Conversation, dict[str, Any]]:
        conversation = Conversation(sample="graph", run=0)
        graph_id = str(uuid.uuid4())
        calls = [
            {
                "tool": "load_skill",
                "args": {"skill": "desmos-graphing"},
                "result": {"status": "loaded", "note": render_template("tool_record_skill_loaded")},
                "step": 1,
                "at": 0,
            },
            {
                "tool": "render_desmos_graph",
                "args": {"expressions": [{"id": "parabola", "latex": "y=x^2", "color": "BLUE"}]},
                "result": {"status": "created", "graphId": graph_id},
                "step": 2,
                "at": 0,
            },
        ]
        conversation.rows += [
            Row("user", "画一个 y=x^2 的图像"),
            Row("assistant", "画好了，这是 y=x² 的图像：开口向上，顶点在原点。", {"type": "desmos_graph", "graphId": graph_id}, {"calls": calls}),
        ]
        return conversation, {"kind": "typed", "user_text": "它的对称轴是什么？用一句话回答。", "ordinary": True}

    def handed_over_history() -> tuple[Conversation, dict[str, Any]]:
        conversation = Conversation(sample="lin", run=0)
        _lin_handed_over(conversation)
        # Only the hand-over turn is replayed with calls: the questionnaire
        # turn before it is handed over as text, so this history has no call
        # that ends a turn.
        conversation.rows[1].tool_log_json = None
        return conversation, {"kind": "typed", "user_text": "现在生成到哪一步了？"}

    def questionnaire_history() -> tuple[Conversation, dict[str, Any]]:
        conversation = Conversation(sample="lin", run=0)
        card, answer = _lin_first_round(conversation)
        text = questionnaire_service.render_answer_text(card["questions"], answer["answers"])
        return conversation, {"kind": "answer", "user_text": text, "user_tool": answer}

    def unbound_history() -> tuple[Conversation, dict[str, Any]]:
        conversation = Conversation(sample="lin", run=0)
        _lin_handed_over(conversation)
        return conversation, {"kind": "typed", "user_text": "谢谢。另外问一下，什么是加速度？用两句话讲。", "ordinary": True}

    async def switched_history() -> tuple[Conversation, dict[str, Any]]:
        """小林's first turn run live on the route's own model (its real
        calls, as recorded), then the answer handed to the model under test."""
        words = s.samples()["questionnaires"]["lin"]["words"]
        use_primary_only()
        try:
            for _ in range(3):
                conversation = Conversation(sample="lin", run=0)
                first = await run_turn(conversation, user_id, "typed", words, settings_text)
                if first.questionnaire and first.calls and not first.error:
                    break
            else:
                raise RuntimeError("the route's model did not send a questionnaire in three tries")
        finally:
            use_primary_only(model)
        card = first.questionnaire
        answers = questionnaire_service.check_answers(card["questions"], answers_for("lin", card, first=True))
        text = questionnaire_service.render_answer_text(card["questions"], answers)
        return conversation, {"kind": "answer", "user_text": text, "user_tool": questionnaire_service.answer_tool(card, answers)}

    kinds: dict[str, Any] = {
        "a  calls+returns then assistant text (ordinary chat, a graph)": graph_history,
        "a2 calls+returns then assistant text (course chat, the hand-over)": handed_over_history,
        "b  calls+returns then a user message (a questionnaire)": questionnaire_history,
        "c  tools in the history not bound this turn (after confirmation)": unbound_history,
    }
    if model:
        kinds["e  the earlier turn's calls made live by the route's model, this turn by the model under test"] = switched_history
    results: dict[str, Any] = {}
    for name, build in kinds.items():
        outcomes = []
        for run in range(1, runs + 1):
            built = build()
            conversation, turn_args = await built if asyncio.iscoroutine(built) else built
            messages = tool_records.history(conversation.rows, user_tool=turn_args.get("user_tool"))
            if run == 1:
                log(f"\n== {name}\n   history:\n     " + "\n     ".join(history_shape(messages)) + "\n     user: (this turn)")
            try:
                turn = await run_turn(conversation, user_id, settings_text=settings_text, **turn_args)
            except HistoryRefused as refused:
                outcomes.append({"accepted": False, "error": str(refused)})
                continue
            show(f"{name[:2].strip()}#{run}", turn)
            accepted = turn.error is None and bool(turn.text or turn.calls)
            outcomes.append(
                {
                    "accepted": accepted,
                    "error": turn.error,
                    "raw_error": turn.raw_error,
                    "retried": turn.retried,
                    "text": turn.text[:200],
                    "tools": [call["tool"] for call in turn.calls],
                    "first_text_ms": turn.first_text_ms,
                }
            )
        results[name] = outcomes
    verdict = {name: all(o["accepted"] for o in outcomes) for name, outcomes in results.items()}
    route = get_routes()[AIUseCase.COURSE_CHAT][0]
    return {
        "model": f"{route.platform}:{route.model}",
        "accepted_every_kind": all(verdict.values()),
        "by_kind": verdict,
        "runs": results,
    }


# ---------- report ----------


def percentile(values: list[int], p: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(p * (len(ordered) - 1))))]


def spread(values: list[int]) -> dict[str, int | None]:
    return {
        "n": len(values),
        "median": int(statistics.median(values)) if values else None,
        "p90": percentile(values, 0.9),
        "max": max(values) if values else None,
    }


def summary(conversations: list[Conversation], db_ms: list[int]) -> dict[str, Any]:
    passed = [c for c in conversations if all(c.verdict.values())]
    turns = [t for c in conversations for t in c.turns]
    questionnaire_turns = [t for t in turns if t.questionnaire]
    handover_turns = [t for t in turns if t.started]
    write_turns = [t for t in turns if t.by(WRITE_COURSE_SLOTS)]

    def of(found: list[Turn], attr: str) -> dict[str, int | None]:
        return spread([getattr(t, attr) for t in found if getattr(t, attr) is not None])

    start_calls = [call for t in turns for call in t.start_calls]
    writes = [call for t in turns for call in t.by(WRITE_COURSE_SLOTS)]
    rejected = [call for call in start_calls if call != "started"]
    zhou = [c for c in conversations if c.sample == "zhou"]
    copies = {f"{c.sample}#{c.run}": c.stated_copies for c in conversations if c.stated_copies}
    # The line set on 2026-12-03 for the run after the two SOP changes.
    line = {
        "automatic_criteria_9_of_10": len(passed) >= 9,
        "zhou_depth_asked_4_of_5": sum(1 for c in zhou if c.depth_asked) >= 4,
        "no_questionnaire_answer_copied_into_a_slot": not copies,
        "handover_rejections_at_most_2": len(rejected) <= 2,
    }
    return {
        "conversations": len(conversations),
        "passed_all": len(passed),
        "pass_line": "9 of 10" if len(conversations) == 10 else f"{len(conversations)} run",
        "line": {**line, "passed": len(conversations) == 10 and all(line.values())},
        "zhou_depth_asked": f"{sum(1 for c in zhou if c.depth_asked)} of {len(zhou)}",
        "depth_asked_all": f"{sum(1 for c in conversations if c.depth_asked)} of {len(conversations)}",
        "questionnaire_answers_copied_into_slots": copies,
        "criteria_pass_counts": {
            key: sum(1 for c in conversations if c.verdict.get(key)) for key in (conversations[0].verdict if conversations else {})
        },
        "started": sum(1 for c in conversations if c.started),
        "first_text_ms": {
            "all_turns": of(turns, "first_text_ms"),
            "turn_1": of([c.turns[0] for c in conversations if c.turns], "first_text_ms"),
            "questionnaire_turns": of(questionnaire_turns, "first_text_ms"),
            "handover_turns": of(handover_turns, "first_text_ms"),
        },
        "first_visible_ms_all_turns": of(turns, "first_visible_ms"),
        "turn_total_ms": {
            "all_turns": of(turns, "total_ms"),
            "questionnaire_turns": of(questionnaire_turns, "total_ms"),
            "handover_turns": of(handover_turns, "total_ms"),
        },
        "requests_per_turn": {
            "all_turns": spread([t.requests for t in turns if t.requests is not None]),
            "distribution": {
                str(n): sum(1 for t in turns if t.requests == n) for n in sorted({t.requests for t in turns if t.requests})
            },
        },
        "write_turns": len(write_turns),
        "merged_write_with_another_tool": f"{sum(1 for t in write_turns if t.merged_write)} of {len(write_turns)}",
        "spoke_in_the_write_step": f"{sum(1 for t in write_turns if t.spoke_with_write)} of {len(write_turns)}",
        "spoke_before_start": f"{sum(1 for t in turns if t.spoke_before_start)} of {sum(1 for t in turns if t.start_calls)}",
        "spoke_before_questionnaire": f"{sum(1 for t in questionnaire_turns if t.pre_tool_text.strip())} of {len(questionnaire_turns)}",
        "handover_calls": {
            "total": len(start_calls),
            "rejected": [call for call in start_calls if call != "started"],
            "conversations_with_a_rejection": sum(
                1 for c in conversations if any(call != "started" for t in c.turns for call in t.start_calls)
            ),
        },
        "writes": {
            "total": len(writes),
            "refused": [call["result"].get("errors") for call in writes if call["result"].get("status") != "ok"],
        },
        "answers_carried_by_fallback": [c.carried_by_fallback for c in conversations if c.started],
        "invalid_questionnaires": sum(t.invalid_questionnaires for t in turns),
        "retried_turns": [t.retried for t in turns if t.retried],
        "notes": {f"{c.sample}#{c.run}": c.notes for c in conversations if c.notes},
        "hints_for_reading_b": {f"{c.sample}#{c.run}": c.hints for c in conversations if c.hints},
        "db_before_stream_ms": {"median": int(statistics.median(db_ms)) if db_ms else None, "samples": db_ms},
    }


async def db_overhead(user_id: uuid.UUID) -> list[int]:
    """What a course turn costs on this link before the stream starts: the
    conversation lookup, the history read, and the questionnaires submitted
    in the whole conversation (on a missing id: the same round trips)."""
    out = []
    for _ in range(5):
        started = time.monotonic()
        async with AsyncSessionLocal() as db:
            await conversation_service.get_owned_conversation(db, user_id=user_id, conversation_id=uuid.uuid4())
            await conversation_service.load_recent_history(db, conversation_id=uuid.uuid4())
            await questionnaire_service.answers_in(db, conversation_id=uuid.uuid4())
        out.append(int((time.monotonic() - started) * 1000))
    return out


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", required=True, type=uuid.UUID)
    parser.add_argument("--acceptance", action="store_true", help="only the history kinds, --runs requests each")
    parser.add_argument("--runs", type=int, default=None, help="conversations per sample (default 5); requests per kind with --acceptance (default 3)")
    parser.add_argument("--report", default=None)
    parser.add_argument("--model", default=None, help="with --acceptance: another model of the primary platform to test")
    parser.add_argument("--typed-past", action="store_true", help="the group that types instead of answering the first questionnaire (6 conversations)")
    args = parser.parse_args()
    init_ai_runtime()
    use_primary_only()
    capture_raw_errors()
    for use_case in (AIUseCase.COURSE_CHAT, AIUseCase.TEXT_CHAT):
        log(f"{use_case.value} routes: " + ", ".join(f"{r.platform}:{r.model} ({r.timeout_s}s)" for r in get_routes()[use_case]))
    code = 0
    try:
        if args.acceptance:
            result = await acceptance(args.user_id, args.runs or 3, args.model)
            report = args.report or "/tmp/probe_tool_history.json"
            log("\n== acceptance\n" + json.dumps({k: result[k] for k in ("model", "accepted_every_kind", "by_kind")}, ensure_ascii=False, indent=2))
            Path(report).write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str), "utf-8")
            code = 0 if result["accepted_every_kind"] else 3
        elif args.typed_past:
            typed_group: list[Conversation] = []
            quits: list[Conversation] = []
            refused = None
            try:
                for style in TYPED_PAST:
                    for sample in ("lin", "zhou"):
                        log(f"\n== {sample} / typed past: {style}")
                        conversation = await run_conversation(sample, 1, args.user_id, style=style)
                        log(f"   typed-past verdict: {conversation.typed_verdict} {'; '.join(conversation.notes)}")
                        typed_group.append(conversation)
                for sample in ("lin", "zhou"):
                    log(f"\n== {sample} / the exception: he doesn't want the course")
                    conversation = await run_conversation(sample, 1, args.user_id, style="quit")
                    log(f"   verdict: {conversation.typed_verdict}")
                    quits.append(conversation)
            except HistoryRefused as exc:
                refused, code = str(exc), 3
            result = typed_past_summary(typed_group, quits)
            result["history_refused"] = refused
            report = args.report or "/tmp/probe_typed_past.json"
            log("\n== typed-past summary\n" + json.dumps(result, ensure_ascii=False, indent=2))
            Path(report).write_text(
                json.dumps({"summary": result, "conversations": [asdict(c) for c in [*typed_group, *quits]]}, ensure_ascii=False, indent=2, default=str),
                "utf-8",
            )
        else:
            conversations: list[Conversation] = []
            db_ms = await db_overhead(args.user_id)
            log(f"db before the stream: {db_ms} ms")
            refused = None
            try:
                for run in range(1, (args.runs or 5) + 1):
                    for sample in ("lin", "zhou"):
                        log(f"\n== {sample} #{run}")
                        conversation = await run_conversation(sample, run, args.user_id)
                        log(f"   verdict: {conversation.verdict} {'; '.join([*conversation.notes, *conversation.hints])}")
                        conversations.append(conversation)
            except HistoryRefused as exc:
                refused, code = str(exc), 3
            result = summary(conversations, db_ms)
            result["history_refused"] = refused
            report = args.report or "/tmp/probe_course_chat.json"
            log("\n== summary\n" + json.dumps(result, ensure_ascii=False, indent=2))
            Path(report).write_text(
                json.dumps({"summary": result, "conversations": [asdict(c) for c in conversations]}, ensure_ascii=False, indent=2, default=str),
                "utf-8",
            )
        log(f"report written to {report}")
    finally:
        await drain_protected_writes()
        await shutdown_ai_runtime()
        await engine.dispose()
    return code


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
