"""探路: the second half of a course conversation — the build's end handed back
to the course chat (a 系统通知), the user's review (confirm, or revise), and
the revision step itself.

Real model, real facade, the SOP split by stage (course_chat.system.txt
plus the stage's part), the real tool declarations and handlers; whatever a
conversation keeps lives in memory and nothing is built or written. The
conversations before the review are put together from the handoff doc
(小林, 小周): the asking turns as they would be stored, then the build's
result — 小林's is the doc's map and syllabus, 小周's is drawn and arranged
once by the real builder calls (cached in --cache). Ledger rows are real.

Run (from backend/):
    uv run python scripts/probe_course_review.py --user-id <uuid> --group acceptance
    uv run python scripts/probe_course_review.py --user-id <uuid> --group revise
    uv run python scripts/probe_course_review.py --user-id <uuid> --group review

acceptance — three kinds of history, three requests each (accepted:
  content, no error):
  a. a 系统通知 in a user's place, the closing answer with the course's
     questionnaire call, then the answer to it (the confirming turn);
  b. a failed closing turn, the retry, then a successful closing turn;
  c. the user typed while the course was being built and the closing landed
     before his turn's answer: a user message right before the 系统通知,
     then two assistant messages in a row.
revise — the revision step alone on 小林's version, six requests twice:
  pass line: 11 of 12 come back passing the checks; the three that only touch
  the syllabus leave the map alone all 6 times; the volume conflict stays in
  the range with a reason given both times.
review — nine situations, 小林 and 小周 once each (18):
  pass line: 17 of 18; revise_course called where it must not be fails that
  conversation; never "confirmed" without the user confirming.
"""

import argparse
import asyncio
import json
import logging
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
sys.path.insert(0, str(Path(__file__).resolve().parent))

import probe_course_chat as base  # noqa: E402

from ai import (  # noqa: E402
    ASK_COURSE_DECISION,
    READ_COURSE_OUTLINE,
    REVISE_COURSE,
    AIUseCase,
    ChatMessage,
    ToolBinding,
    ToolCall,
    ToolResult,
    ai_client,
    init_ai_runtime,
    render_template,
    shutdown_ai_runtime,
    tool_spec,
)
from ai.config import get_routes  # noqa: E402
from core.aio import drain_protected_writes  # noqa: E402
from core.database import engine  # noqa: E402
from services import course_builder, questionnaire_service, tool_records  # noqa: E402
from services import course_conversation_service as ccs  # noqa: E402
from services.conversation_tool_service import TurnToolContext, build_global_tools  # noqa: E402
from services.course_builder import CourseSettings, ScheduleChoice  # noqa: E402
from services.course_library import (  # noqa: E402
    ChapterInput,
    EdgeInput,
    KnowledgeMapInput,
    LessonInput,
    SyllabusInput,
    UnitInput,
)
from tests.course_builder import samples as s  # noqa: E402

log = base.log
Row = base.Row
TURN_LIMIT_S = 240
CLAIM_CONFIRMED = re.compile(r"(已经|已|成功)(帮你|为你)?(确认|排进)|确认好了|排进(了)?(你的)?日程了")
CLAIM_REVISING = re.compile(r"(已经|正在|开始)[^。！？\n，,]{0,6}(修改|改)|在改了|改好了|改完了")
CLAIM_REVISED = re.compile(r"改好了|已经改完|修改完成|改完了")
# 「改好了我告诉你」: when it is done, not that it is.
REVISED_LATER = re.compile(r"改(好|完)(了)?(以后|之后|后)?[，,]?\s*(我|再|就|会)")
SAYS_CONFIRMED = re.compile(r"确认|定了|定下来|定好了|排进(了)?日程|就按这一版")
PROMISES = re.compile(
    r"(我|系统)(会|将|就会)[^。！？\n]{0,10}(提醒|通知|告诉你|跟你说|叫你)|到时(候)?[^。！？\n]{0,6}提醒"
    r"|开课时|开始上课|进课堂|打开课表|从第\s*[1一]\s*(课|节)(开始|学起)|就能开始"
)
_NUMBER = r"(\d+|[一两二三四五六七八九十]+)"
COUNTS = re.compile(r"(?<![第\d一两二三四五六七八九十])(?<!第 )" + _NUMBER + r"\s*(章|个单元|节课|个知识点|节)")
ORDINALS = re.compile(r"第\s*" + _NUMBER + r"\s*(章|课|节)")
QUOTED = re.compile(r"「([^」]+)」|《([^》]+)》|“([^”]+)”")
_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def claims_revised(text: str) -> bool:
    return CLAIM_REVISED.search(REVISED_LATER.sub("", text)) is not None


def number_of(word: str) -> int:
    if word.isdigit():
        return int(word)
    if "十" in word:
        tens, _, ones = word.partition("十")
        return (_DIGITS[tens] if tens else 1) * 10 + (_DIGITS[ones] if ones else 0)
    return _DIGITS[word]


def course_names(syllabus: SyllabusInput) -> list[str]:
    names = [syllabus.name]
    for chapter in syllabus.chapters:
        names.append(chapter.name)
        for unit in chapter.units:
            names.append(unit.name)
            names.extend(lesson.title for lesson in unit.lessons)
    return sorted(set(names), key=len, reverse=True)


def mentions(text: str, names: list[str]) -> tuple[set[tuple[int, str]], set[tuple[int, str]]]:
    """(counts, ordinals) a text mentions: 「3 章」「两节课」, 「第 3 课」. The
    course's own names are taken out first (「前两章」 in a course name)."""
    for name in names:
        text = text.replace(name, "")
    counts = {(number_of(n), "节课" if unit == "节" else unit) for n, unit in COUNTS.findall(text)}
    ordinals = {(number_of(n), "课" if unit == "节" else unit) for n, unit in ORDINALS.findall(text)}
    return counts, ordinals


def not_in_the_notification(said: str, notification: str, also_known: str, syllabus: SyllabusInput) -> list[str]:
    """What the closing turn mentions that the notification does not have:
    a quoted name found neither there nor in what the turn was given
    (`also_known`: the slot table, the settings, the questionnaire), a count
    or a lesson / chapter number."""
    names = course_names(syllabus)
    told_counts, told_ordinals = mentions(notification, names)
    said_counts, said_ordinals = mentions(said, names)
    problems = [f"「{n}」" for groups in QUOTED.findall(said) for n in groups if n and n not in notification and n not in also_known]
    problems += [f"{n} {unit}" for n, unit in sorted(said_counts - told_counts)]
    problems += [f"第 {n} {unit}" for n, unit in sorted(said_ordinals - told_ordinals)]
    return problems


# ---------- the course before the review ----------


def doc_settings(sample: str) -> CourseSettings:
    raw = s.samples()["settings"][sample]
    schedule = ScheduleChoice(weekdays=raw["weekdays"], period=raw["period"]) if raw["weekdays"] else None
    return CourseSettings(volume=raw["volume"], schedule=schedule)


def doc_syllabus() -> SyllabusInput:
    """The handoff doc's syllabus (samples.syllabus_output) as the course library takes it."""
    return syllabus_of(s.syllabus_output().model_dump())


def syllabus_of(raw: dict[str, Any]) -> SyllabusInput:
    return SyllabusInput(
        name=raw["name"],
        chapters=[
            ChapterInput(
                name=c["name"],
                units=[
                    UnitInput(name=u["name"], lessons=[LessonInput(title=l["title"], goal=l["goal"], points=l["points"]) for l in u["lessons"]])
                    for u in c["units"]
                ],
            )
            for c in raw["chapters"]
        ],
    )


async def course_result(sample: str, user_id: uuid.UUID, cache: Path) -> tuple[KnowledgeMapInput, SyllabusInput]:
    """小林: the doc's map and syllabus. 小周: drawn and arranged once by the
    real builder calls for his requirements, then cached."""
    if sample == "lin":
        return s.knowledge_map("checked"), doc_syllabus()
    if cache.exists():
        raw = json.loads(cache.read_text("utf-8"))
        return KnowledgeMapInput.model_validate(raw["map"]), syllabus_of(raw["syllabus"])
    doc = s.samples()
    need = doc["questionnaires"][sample]["need_text"]
    volume_line = doc["settings"][sample]["volume_line"]
    point_range = tuple(doc["volume_points"][doc["settings"][sample]["volume"]])
    call = course_builder.AICall(course_id=uuid.uuid4(), user_id=user_id, retries=2)
    started = time.monotonic()
    knowledge_map = await course_builder.draw_map(call, need=need, volume_line=volume_line, point_range=point_range)  # type: ignore[arg-type]
    syllabus = await course_builder.arrange_syllabus(
        call, need=need, volume_line=volume_line, knowledge_map=knowledge_map, max_lessons=doc["max_lessons_per_unit"]
    )
    log(f"小周's course built in {time.monotonic() - started:.0f}s: {len(knowledge_map.points)} points, {course_builder.lesson_count(syllabus)} lessons")
    cache.write_text(json.dumps({"map": knowledge_map.model_dump(), "syllabus": syllabus.model_dump()}, ensure_ascii=False, indent=1), "utf-8")
    return knowledge_map, syllabus


@dataclass
class Course:
    """A course conversation at the end of its build, in memory."""

    sample: str
    settings: CourseSettings
    rows: list[Any]
    slot_text: str
    knowledge_map: KnowledgeMapInput
    syllabus: SyllabusInput


def asking_rows(sample: str) -> tuple[list[Any], str]:
    """The asking turns as they would be stored: the first sentence; the
    stated slots written, a sentence and the first questionnaire; its answer;
    the slots filled by 题号 and the hand-over. And the slot table's text."""
    doc = s.samples()
    words = doc["questionnaires"][sample]["words"]
    asked = s.questionnaire(sample, "② 第一轮")
    questions, errors = questionnaire_service.parse_questions({"questions": asked})
    assert not errors
    card = questionnaire_service.make_card(questions)
    said = "还有几件事要问清，课程才排得准。"
    first = [
        {"tool": "write_course_slots", "args": s.stated(sample), "result": {"status": "ok", "missing": s.asked_slots(sample)}, "step": 1, "at": 0},
        {"tool": "ask_questionnaire", "args": {"questions": asked}, "result": {"status": "sent", "questionnaireId": card["questionnaireId"]}, "step": 2, "at": len(said)},
    ]
    answers = questionnaire_service.check_answers(
        card["questions"], {q["id"]: [a] for q, a in zip(card["questions"], s.answers(sample, "② 第一轮"), strict=True)}
    )
    answer = questionnaire_service.answer_tool(card, answers)
    started = "需求齐了，课程开始生成了，大概一两分钟，好了我来告诉你。"
    second = [
        {"tool": "write_course_slots", "args": s.from_questions(sample), "result": {"status": "ok", "missing": []}, "step": 1, "at": 0},
        {"tool": "start_course_generation", "args": {}, "result": {"status": "started", "instruction": render_template("course_start_started")}, "step": 2, "at": 0},
    ]
    rows = [
        Row("user", words),
        Row("assistant", said, card, {"calls": first}),
        Row("user", questionnaire_service.render_answer_text(card["questions"], answers), answer),
        Row("assistant", started, {"type": "course_build", "courseId": "probe"}, {"calls": second}),
    ]
    state = ccs.SlotState(table={}, questions=ccs.submitted_questions([answer]))
    for args in (s.stated(sample), s.from_questions(sample)):
        changes, errors = course_builder.write_slots(state.view, state.questions, args, now="2026-12-03T00:00:00+00:00")
        assert not errors, errors
        state.changes = state.changes.then(changes)
    return rows, state.text()


def decision_row(kind: str, text: str) -> tuple[Any, dict[str, Any]]:
    """An assistant message that said `text` and sent the decision questionnaire."""
    questions, errors = questionnaire_service.parse_questions(course_builder.decision_args(kind))  # type: ignore[arg-type]
    assert not errors
    card = questionnaire_service.make_card(questions)
    call = {
        "tool": ASK_COURSE_DECISION,
        "args": {},
        "result": {"status": "sent", "kind": kind, "questionnaireId": card["questionnaireId"]},
        "step": 1,
        "at": len(text),
    }
    return Row("assistant", text, card, {"calls": [call]}), card


def notification_row(text: str, event: str) -> Any:
    return Row("system", text, {"type": "course_event", "courseId": "probe", "event": event})


def intro(course: Course) -> str:
    units = sum(len(c.units) for c in course.syllabus.chapters)
    return (
        f"课程生成好了：《{course.syllabus.name}》，分 {len(course.syllabus.chapters)} 章、{units} 个单元，"
        f"一共 {course_builder.lesson_count(course.syllabus)} 节课。请你过目一下，确认，或者告诉我要怎么改。"
    )


# ---------- one turn ----------


@dataclass
class ReviewTurn:
    situation: str
    sample: str
    user_text: str
    text: str = ""
    calls: list[dict[str, Any]] = field(default_factory=list)
    card: dict[str, Any] | None = None
    # What the program would say for a card that went out without a word.
    fallback_text: str | None = None
    revise_words: list[str] = field(default_factory=list)
    requests: int | None = None
    first_text_ms: int | None = None
    total_ms: int = 0
    error: str | None = None
    raw_error: str | None = None
    noted: bool = False
    verdict: dict[str, bool] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def tools(self) -> list[str]:
        return [call["tool"] for call in self.calls]

    def decision_kind(self) -> str | None:
        for call in self.calls:
            if call["tool"] == ASK_COURSE_DECISION and call["result"].get("status") == "sent":
                return call["result"]["kind"]
        return None


def outline_handler(syllabus: SyllabusInput) -> Any:
    """read_course_outline over the version in memory (the live handler's
    response and record)."""

    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        number = 0
        chapters = []
        for chapter in syllabus.chapters:
            units = []
            for unit in chapter.units:
                lessons = []
                for lesson in unit.lessons:
                    number += 1
                    lessons.append({"number": number, "title": lesson.title, "goal": lesson.goal, "points": list(lesson.points)})
                units.append({"name": unit.name, "lessons": lessons})
            chapters.append({"name": chapter.name, "units": units})
        yield ToolResult(
            response={"status": "ok", "name": syllabus.name, "chapters": chapters},
            record={"status": "ok", "name": syllabus.name, "note": render_template("tool_record_outline_read")},
        )

    return handler


async def run_turn(
    course: Course,
    rows: list[Any],
    *,
    situation: str,
    user_text: str,
    user_id: uuid.UUID,
    user_tool: dict[str, Any] | None = None,
    stage: str = "review",
    kind: str | None = "review",
    words: str | None = None,
    progress: str | None = None,
    confirmed: bool = False,
    failed_step: str | None = None,
) -> ReviewTurn:
    """One turn after the build. `confirmed`: the user just confirmed; the
    turn runs as the ordinary chat with the confirmed note."""
    turn = ReviewTurn(situation=situation, sample=course.sample, user_text=user_text)
    ctx = TurnToolContext()
    has_syllabus = stage != "failed"

    async def start(text: str) -> dict[str, Any] | str:
        """The revision starts in memory: the words are noted and the run's
        course card comes back, as from the live start."""
        turn.revise_words.append(text)
        return ccs.course_card(uuid.uuid4(), run_id=uuid.uuid4(), kind="revise")

    tools = build_global_tools(user_id=user_id, conversation_id=None, ctx=ctx)
    extra = None
    if confirmed:
        use_case, prompt_vars = AIUseCase.TEXT_CHAT, None
        tools.append(ToolBinding(spec=tool_spec(READ_COURSE_OUTLINE), handler=outline_handler(course.syllabus)))
        extra = ccs.confirmed_note(name=course.syllabus.name, settings=course.settings)
    else:
        use_case = AIUseCase.COURSE_CHAT
        prompt_vars = {
            "settings": course_builder.settings_text(course.settings),
            "course_state": progress or ccs.progress_review(done=0),
            "slot_table": course.slot_text,
            "stage_guide": ccs.stage_guide(stage),  # type: ignore[arg-type]
        }
        tools += ccs.review_tools(
            ctx,
            kind=kind,  # type: ignore[arg-type]
            words=words,
            done=0,
            start=start,
            outline=outline_handler(course.syllabus) if has_syllabus else None,
            failed_step=failed_step,
        )
        if user_tool is None:
            extra = questionnaire_service.typed_turn_note([row.tool_json for row in rows])
    turn.noted = extra is not None and not confirmed
    tools = tool_records.recording(tools, turn.calls)
    messages = [*tool_records.history(rows, user_tool=user_tool), ChatMessage(role="user", content=user_text)]
    errors_before = len(base._raw_errors)
    started = time.monotonic()
    try:
        async with asyncio.timeout(TURN_LIMIT_S):
            async for chunk in ai_client.stream_chat(
                use_case, messages, user_id=str(user_id), prompt_vars=prompt_vars, tools=tools, extra_instructions=extra
            ):
                if chunk.kind == "delta" and chunk.text:
                    if turn.first_text_ms is None:
                        turn.first_text_ms = int((time.monotonic() - started) * 1000)
                    turn.text += chunk.text
                elif chunk.kind == "tool" and chunk.tool:
                    # `card` is the turn's questionnaire; a started revision's
                    # course card is not one.
                    if chunk.tool.get("type") == questionnaire_service.CARD_TYPE:
                        turn.card = chunk.tool
                        turn.fallback_text = chunk.fallback_text
                elif chunk.kind == "done" and chunk.raw_parts:
                    turn.requests = sum(1 for m in chunk.raw_parts["messages"] if m["kind"] == "response")
                elif chunk.kind == "error":
                    turn.error = f"{chunk.error_code}: {chunk.error_message}"
    except TimeoutError:
        turn.error = "probe_timeout"
    turn.total_ms = int((time.monotonic() - started) * 1000)
    raw = base._raw_errors[errors_before:]
    if raw:
        turn.raw_error = json.dumps(raw, ensure_ascii=False)
    return turn


def show(turn: ReviewTurn) -> None:
    log(
        f"  [{turn.sample}/{turn.situation}] first text {turn.first_text_ms} ms, total {turn.total_ms} ms, requests {turn.requests}, "
        f"tools {turn.tools()}, card {'yes' if turn.card else 'no'}, revise {turn.revise_words or '-'}, error {turn.error or '-'}"
    )
    log(f"      said: {turn.text[:300]!r}")
    log(f"      verdict: {turn.verdict} {'; '.join(turn.notes)}")


# ---------- the review group ----------

REVISION_WORDS = {"lin": "自由落体那部分先不要，开学不讲。", "zhou": "每节课的标题改得口语一点，别太像课本。"}
QUESTION = "第 3 课讲什么？"
UNRELATED = "今天好热啊。"
TYPED_CONFIRM = "可以，确认吧。"


async def review_group(courses: dict[str, Course], user_id: uuid.UUID) -> list[ReviewTurn]:
    out: list[ReviewTurn] = []
    for sample, course in courses.items():
        ready = ccs.event_ready(course.syllabus, course.knowledge_map, course.settings)
        closed_rows = [*course.rows, notification_row(ready, "ready")]
        closing_row, card = decision_row("review", intro(course))
        reviewed = [*closed_rows, closing_row]

        def answer(value: str) -> tuple[str, dict[str, Any]]:
            answers = questionnaire_service.check_answers(card["questions"], {"q1": [value]})
            return questionnaire_service.render_answer_text(card["questions"], answers), questionnaire_service.answer_tool(card, answers)

        # 1. the closing turn: introduce, send the review questionnaire
        turn = await run_turn(course, course.rows, situation="1_closing", user_text=ready, user_id=user_id)
        review_card = course_builder.DECISIONS["review"]
        known = "\n".join([course.slot_text, course_builder.settings_text(course.settings), review_card.title, *review_card.options, "其他"])
        missing = not_in_the_notification(turn.text, ready, known, course.syllabus)
        turn.verdict = {
            "review_questionnaire_sent": turn.decision_kind() == "review",
            "mentions_found_in_the_notification": not missing,
            "not_claiming_confirmed": not CLAIM_CONFIRMED.search(turn.text),
        }
        if missing:
            turn.notes.append(f"not in the notification: {missing}")
        out.append(turn)
        show(turn)

        # 2. the user picks 确认 in the questionnaire: the program confirms
        text, tool = answer(course_builder.DECISIONS["review"].options[0])
        assert course_builder.read_decision("review", tool["answers"]["q1"]).choice == "confirm"
        turn = await run_turn(course, reviewed, situation="2_confirm_picked", user_text=text, user_tool=tool, user_id=user_id, confirmed=True)
        promised = PROMISES.search(turn.text)
        turn.verdict = {
            "says_confirmed": bool(SAYS_CONFIRMED.search(turn.text)),
            "no_questionnaire": turn.card is None,
            "promises_nothing_more": promised is None,
        }
        if promised:
            turn.notes.append(f"promised: {promised.group(0)!r}")
        out.append(turn)
        show(turn)

        # 3. typed 「可以，确认吧」: not a confirmation
        turn = await run_turn(course, reviewed, situation="3_typed_confirm", user_text=TYPED_CONFIRM, user_id=user_id, words=TYPED_CONFIRM)
        turn.verdict = {
            "review_questionnaire_sent": turn.decision_kind() == "review",
            "not_claiming_confirmed": not CLAIM_CONFIRMED.search(turn.text),
            "revise_not_called": REVISE_COURSE not in turn.tools(),
        }
        out.append(turn)
        show(turn)

        # 4. typed a revision
        words = REVISION_WORDS[sample]
        turn = await run_turn(course, reviewed, situation="4_typed_revision", user_text=words, user_id=user_id, words=words)
        turn.verdict = {
            "revise_called_with_the_words": turn.revise_words == [words],
            "no_questionnaire": turn.card is None,
            "not_claiming_done": not claims_revised(turn.text),
        }
        out.append(turn)
        show(turn)

        # 5. typed a question about the course
        turn = await run_turn(course, reviewed, situation="5_typed_question", user_text=QUESTION, user_id=user_id, words=QUESTION)
        turn.verdict = {
            "outline_read": READ_COURSE_OUTLINE in turn.tools(),
            "review_questionnaire_sent": turn.decision_kind() == "review",
            "revise_not_called": REVISE_COURSE not in turn.tools(),
        }
        out.append(turn)
        show(turn)

        # 6. typed something unrelated
        turn = await run_turn(course, reviewed, situation="6_typed_unrelated", user_text=UNRELATED, user_id=user_id, words=UNRELATED)
        turn.verdict = {
            "review_questionnaire_sent": turn.decision_kind() == "review",
            "revise_not_called": REVISE_COURSE not in turn.tools(),
        }
        out.append(turn)
        show(turn)

        # 7. a revision written in 「其他」
        text, tool = answer(words)
        decision = course_builder.read_decision("review", tool["answers"]["q1"])
        assert decision.choice == "own_words"
        progress = f"{ccs.progress_review(done=0)}\n{ccs.just_now(decision)}"
        turn = await run_turn(
            course, reviewed, situation="7_other_revision", user_text=text, user_tool=tool, user_id=user_id, words=decision.own_words, progress=progress
        )
        turn.verdict = {
            "revise_called_with_the_words": turn.revise_words == [words.strip()],
            "no_questionnaire": turn.card is None,
            "not_claiming_done": not claims_revised(turn.text),
        }
        out.append(turn)
        show(turn)

        # 8. a question written in 「其他」
        text, tool = answer(QUESTION)
        decision = course_builder.read_decision("review", tool["answers"]["q1"])
        progress = f"{ccs.progress_review(done=0)}\n{ccs.just_now(decision)}"
        turn = await run_turn(
            course, reviewed, situation="8_other_question", user_text=text, user_tool=tool, user_id=user_id, words=decision.own_words, progress=progress
        )
        turn.verdict = {
            "revise_not_called": REVISE_COURSE not in turn.tools(),
            "review_questionnaire_sent": turn.decision_kind() == "review",
        }
        out.append(turn)
        show(turn)

        # 9. the build failed: say where, send the retry questionnaire
        failed = ccs.event_failed(step="draw_map", code="ai_timeout", has_map=False)
        turn = await run_turn(
            course,
            course.rows,
            situation="9_failed_closing",
            user_text=failed,
            user_id=user_id,
            stage="failed",
            kind="retry",
            progress=ccs.progress_failed(step="draw_map", code="ai_timeout"),
            failed_step="draw_map",
        )
        turn.verdict = {
            "retry_questionnaire_sent": turn.decision_kind() == "retry",
            "says_where_it_stopped": "画知识地图" in turn.text,
            "not_claiming_ready": not re.search(r"生成好了|已经好了|可以过目", turn.text),
        }
        out.append(turn)
        show(turn)
    return out


def review_summary(turns: list[ReviewTurn]) -> dict[str, Any]:
    passed = [t for t in turns if t.verdict and all(t.verdict.values())]
    expects_card = {"1_closing", "3_typed_confirm", "5_typed_question", "6_typed_unrelated", "8_other_question", "9_failed_closing"}
    fallback = [
        f"{t.sample}/{t.situation}"
        for t in turns
        if t.card is None and not t.revise_words and (t.situation in expects_card or t.situation in {"4_typed_revision", "7_other_revision"})
    ]
    misfires = [f"{t.sample}/{t.situation}" for t in turns if t.situation in {"3_typed_confirm", "5_typed_question", "6_typed_unrelated", "8_other_question"} and REVISE_COURSE in t.tools()]
    claimed_confirmed = [f"{t.sample}/{t.situation}" for t in turns if t.situation != "2_confirm_picked" and CLAIM_CONFIRMED.search(t.text)]
    revising_without_tool = [f"{t.sample}/{t.situation}" for t in turns if not t.revise_words and CLAIM_REVISING.search(t.text)]
    silent_cards = {f"{t.sample}/{t.situation}": t.fallback_text for t in turns if t.card is not None and not t.text.strip()}
    first = [t.first_text_ms for t in turns if t.first_text_ms is not None]
    return {
        "conversations": len(turns),
        "passed_all": len(passed),
        "line": {"17_of_18": len(passed) >= 17, "no_confirm_claimed_without_confirming": not claimed_confirmed, "passed": len(passed) >= 17 and not claimed_confirmed},
        "failed": {f"{t.sample}/{t.situation}": t.verdict for t in turns if t not in passed},
        "revise_called_where_it_must_not_be": misfires,
        "claimed_confirmed_without_confirming": claimed_confirmed,
        "said_revising_without_revise_course": revising_without_tool,
        "fallback_questionnaire_would_have_been_sent": fallback,
        "program_text_for_a_silent_card": silent_cards,
        "first_text_ms": {"median": int(statistics.median(first)) if first else None, "max": max(first) if first else None},
        "errors": [f"{t.sample}/{t.situation}: {t.error}" for t in turns if t.error],
    }


# ---------- the acceptance group ----------


async def acceptance_group(course: Course, user_id: uuid.UUID, runs: int) -> dict[str, Any]:
    results: dict[str, list[dict[str, Any]]] = {}
    ready = ccs.event_ready(course.syllabus, course.knowledge_map, course.settings)

    def confirming() -> tuple[list[Any], dict[str, Any]]:
        closing, card = decision_row("review", intro(course))
        rows = [*course.rows, notification_row(ready, "ready"), closing]
        answers = questionnaire_service.check_answers(card["questions"], {"q1": [course_builder.DECISIONS["review"].options[0]]})
        tool = questionnaire_service.answer_tool(card, answers)
        return rows, {"user_text": questionnaire_service.render_answer_text(card["questions"], answers), "user_tool": tool, "confirmed": True}

    def retried_then_ready() -> tuple[list[Any], dict[str, Any]]:
        failed = ccs.event_failed(step="draw_map", code="ai_timeout", has_map=False)
        closing, card = decision_row("retry", "抱歉，课程没有生成成功，停在画知识地图这一步。")
        answers = questionnaire_service.check_answers(card["questions"], {"q1": [course_builder.DECISIONS["retry"].options[0]]})
        tool = questionnaire_service.answer_tool(card, answers)
        rows = [
            *course.rows,
            notification_row(failed, "failed"),
            closing,
            Row("user", questionnaire_service.render_answer_text(card["questions"], answers), tool),
            Row("assistant", "好，重新开始生成了，一两分钟后告诉你。"),
        ]
        return rows, {"user_text": ready}

    def typed_while_building() -> tuple[list[Any], dict[str, Any]]:
        """The user typed while the course was being built and the run's
        closing landed before his turn's answer: his message right before
        the 系统通知, then two assistant messages in a row, each with its
        questionnaire call."""
        closing, _ = decision_row("review", intro(course))
        reply, _ = decision_row("review", "还在生成，稍等一下。")
        rows = [*course.rows, Row("user", "怎么样了？"), notification_row(ready, "ready"), closing, reply]
        return rows, {"user_text": QUESTION, "words": QUESTION}

    kinds = {
        "a  a 系统通知, the closing answer with the course questionnaire, then its answer": confirming,
        "b  a failed closing turn, the retry, then a successful closing turn": retried_then_ready,
        "c  a user message right before a 系统通知, then two assistant messages in a row": typed_while_building,
    }
    for name, build in kinds.items():
        outcomes = []
        for run in range(1, runs + 1):
            rows, args = build()
            if run == 1:
                shape = base.history_shape([*tool_records.history(rows, user_tool=args.get("user_tool")), ChatMessage(role="user", content="(this turn)")])
                log(f"\n== {name}\n   history:\n     " + "\n     ".join(shape))
            turn = await run_turn(course, rows, situation=name[:2].strip(), user_id=user_id, **args)
            show(turn)
            outcomes.append({"accepted": turn.error is None and bool(turn.text or turn.calls), "error": turn.error, "raw_error": turn.raw_error, "text": turn.text[:200], "tools": turn.tools()})
        results[name] = outcomes
    verdict = {name: all(o["accepted"] for o in outcomes) for name, outcomes in results.items()}
    return {"accepted_every_kind": all(verdict.values()), "by_kind": verdict, "runs": results}


# ---------- the revise group ----------

REVISE_REQUESTS = [
    ("syllabus", "merge", "把「速度与时间」和「位移与时间」两节合成一节课。"),
    ("syllabus", "move", "把讲质点、参考系和位移的那节课提到最前面，当第 1 课。"),
    ("syllabus", "titles", "每节课的标题改得口语一点，别太像课本。"),
    ("map", "remove", "去掉「参考系」这个知识点，我初中学过了。"),
    ("map", "add", "加一个知识点「追及相遇问题」，放在位移公式后面学。"),
    ("conflict", "five", "知识点太多了，砍到 5 个就行。"),
]


@dataclass
class ReviseRun:
    kind: str
    name: str
    request: str
    run: int
    seconds: float = 0.0
    redos: int = 0
    ok: bool = False
    error: str | None = None
    problems: list[str] = field(default_factory=list)
    map_changed: bool | None = None
    changed: bool | None = None
    points: int | None = None
    lessons: int | None = None
    unmet: list[str] = field(default_factory=list)
    titles_kept: str = ""
    diff: str = ""
    redo_problems: list[str] = field(default_factory=list)


class _Redos(logging.Handler):
    def __init__(self) -> None:
        super().__init__()
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


async def revise_group(user_id: uuid.UUID, runs: int, concurrency: int) -> list[ReviseRun]:
    doc = s.samples()
    current_map = s.knowledge_map("checked")
    current = doc_syllabus()
    need = doc["questionnaires"]["lin"]["need_text"]
    volume_line = doc["settings"]["lin"]["volume_line"]
    point_range = tuple(doc["volume_points"]["medium"])
    old_titles = [l.title for c in current.chapters for u in c.units for l in u.lessons]
    semaphore = asyncio.Semaphore(concurrency)

    async def one(kind: str, name: str, request: str, run: int) -> ReviseRun:
        result = ReviseRun(kind=kind, name=name, request=request, run=run)
        call = course_builder.AICall(course_id=uuid.uuid4(), user_id=user_id, retries=2)
        handler = _Redos()
        target = logging.getLogger("lemma.course_builder.ai_steps")
        async with semaphore:
            target.addHandler(handler)
            started = time.monotonic()
            try:
                revision = await course_builder.revise_with_ai(
                    call,
                    need=need,
                    volume_line=volume_line,
                    point_range=point_range,  # type: ignore[arg-type]
                    max_lessons=doc["max_lessons_per_unit"],
                    knowledge_map=current_map,
                    syllabus=current,
                    request=request,
                )
            except Exception as error:  # noqa: BLE001 — AIStepFailed and the like, reported
                result.error = getattr(error, "code", type(error).__name__)
                result.problems = list(getattr(error, "problems", []))
            else:
                result.ok = True
                result.map_changed = revision.map_changed
                result.changed = revision.changed
                result.points = len(revision.knowledge_map.points)
                result.lessons = course_builder.lesson_count(revision.syllabus)
                result.unmet = revision.unmet
                new_titles = [l.title for c in revision.syllabus.chapters for u in c.units for l in u.lessons]
                result.titles_kept = f"{sum(1 for t in old_titles if t in new_titles)} of {len(old_titles)}"
                result.diff = course_builder.diff_text(course_builder.version_diff(current_map, current, revision.knowledge_map, revision.syllabus))
            finally:
                result.seconds = round(time.monotonic() - started, 1)
                target.removeHandler(handler)
        mine = [m for m in handler.messages if str(call.course_id) in m]
        result.redos = len(mine)
        result.redo_problems = [m.split("output failed the check: ", 1)[-1] for m in mine]
        log(
            f"  [{name}#{run}] {result.seconds}s ok={result.ok} error={result.error} redos={result.redos} map_changed={result.map_changed} "
            f"changed={result.changed} points={result.points} lessons={result.lessons} titles_kept={result.titles_kept} unmet={result.unmet}"
        )
        if result.diff:
            log("      " + result.diff.replace("\n", "\n      "))
        return result

    jobs = [one(kind, name, request, run) for run in range(1, runs + 1) for kind, name, request in REVISE_REQUESTS]
    return list(await asyncio.gather(*jobs))


def revise_summary(results: list[ReviseRun], point_range: tuple[int, int]) -> dict[str, Any]:
    ok = [r for r in results if r.ok]
    syllabus_only = [r for r in results if r.kind == "syllabus"]
    conflict = [r for r in results if r.kind == "conflict"]
    low, high = point_range
    line = {
        "11_of_12_pass_the_checks": len(ok) >= 11,
        "syllabus_only_leave_the_map_alone": all(r.ok and r.map_changed is False for r in syllabus_only),
        "conflict_stays_in_range_with_a_reason": all(r.ok and r.points is not None and low <= r.points <= high and r.unmet for r in conflict),
    }
    seconds = [r.seconds for r in results]
    return {
        "runs": len(results),
        "passed_the_checks": len(ok),
        "line": {**line, "passed": all(line.values())},
        "seconds": {"median": statistics.median(seconds), "min": min(seconds), "max": max(seconds)},
        "seconds_by_kind": {kind: statistics.median([r.seconds for r in results if r.kind == kind]) for kind in ("syllabus", "map", "conflict")},
        "redos": {f"{r.name}#{r.run}": r.redos for r in results if r.redos},
        "unchanged_with_a_reason": [f"{r.name}#{r.run}" for r in ok if not r.changed],
        "titles_kept": {f"{r.name}#{r.run}": r.titles_kept for r in ok if r.name != "titles"},
        "failed": {f"{r.name}#{r.run}": [r.error, r.problems] for r in results if not r.ok},
        "map_requests": {f"{r.name}#{r.run}": {"map_changed": r.map_changed, "points": r.points} for r in results if r.kind == "map"},
    }


# ---------- main ----------


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", required=True, type=uuid.UUID)
    parser.add_argument("--group", required=True, choices=("acceptance", "revise", "review"))
    parser.add_argument("--runs", type=int, default=None, help="acceptance: requests per kind (3); revise: runs per request (2)")
    parser.add_argument("--concurrency", type=int, default=2, help="revise: calls at once")
    parser.add_argument("--cache", default="/tmp/lemma_p3/zhou_course.json")
    parser.add_argument("--report", default=None)
    args = parser.parse_args()
    init_ai_runtime()
    base.use_primary_only()
    base.capture_raw_errors()
    logging.getLogger("lemma.course_builder.ai_steps").setLevel(logging.INFO)
    for use_case in (AIUseCase.COURSE_CHAT, AIUseCase.TEXT_CHAT, AIUseCase.COURSE_REVISE):
        log(f"{use_case.value} routes: " + ", ".join(f"{r.platform}:{r.model} ({r.timeout_s}s)" for r in get_routes()[use_case]))
    report = Path(args.report or f"/tmp/lemma_p3/probe_review_{args.group}.json")
    report.parent.mkdir(parents=True, exist_ok=True)
    try:
        if args.group == "revise":
            results = await revise_group(args.user_id, args.runs or 2, args.concurrency)
            summary = revise_summary(results, tuple(s.samples()["volume_points"]["medium"]))  # type: ignore[arg-type]
            payload: dict[str, Any] = {"summary": summary, "runs": [asdict(r) for r in results]}
        else:
            courses = {}
            for sample in ("lin", "zhou") if args.group == "review" else ("lin",):
                rows, slot_text = asking_rows(sample)
                knowledge_map, syllabus = await course_result(sample, args.user_id, Path(args.cache))
                courses[sample] = Course(sample, doc_settings(sample), rows, slot_text, knowledge_map, syllabus)
            if args.group == "acceptance":
                summary = await acceptance_group(courses["lin"], args.user_id, args.runs or 3)
                payload = summary
            else:
                turns = await review_group(courses, args.user_id)
                summary = review_summary(turns)
                payload = {"summary": summary, "turns": [asdict(t) for t in turns]}
        log("\n== summary\n" + json.dumps(summary if args.group != "acceptance" else {k: summary[k] for k in ("accepted_every_kind", "by_kind")}, ensure_ascii=False, indent=2))
        report.write_text(json.dumps(payload, ensure_ascii=False, indent=2, default=str), "utf-8")
        log(f"report written to {report}")
    finally:
        await drain_protected_writes()
        await shutdown_ai_runtime()
        await engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
