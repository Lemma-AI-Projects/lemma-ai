"""课程生成模式: a conversation that settles a course's requirements and hands
the course over to the course builder.

A conversation is in course mode when it started with course settings
(ai_conversations.course_settings_json, written with the conversation row).
Where it stands is derived on every turn, never stored, and the SOP gives
only the part for that stage (course_stage_<stage>.txt):
- asking    — no course yet: the course chat (COURSE_CHAT: the chat prompt
              plus the SOP) with the questionnaire, write_course_slots and
              start_course_generation;
- building  — a run is going on (drawing, arranging, revising, or writing
              its closing turn): told the progress; the slot table is shown
              and can no longer be written;
- review    — a version is ready: ask_course_decision (the review
              questionnaire) and, on a turn where the user wrote something
              himself, revise_course;
- failed    — the last run failed: ask_course_decision (try again);
- confirmed — an ordinary chat that keeps read_course_outline;
- the course deleted — an ordinary chat (resolve returns None).
read_course_outline is bound once the course has a syllabus. After the
hand-over neither the generic questionnaire nor start_course_generation is
bound.

A run ends with its closing turn (close_turn, run by the build's task): a
系统通知 (a system message the user doesn't see) tells the course chat how
the run went, and its answer ends with the decision questionnaire. What the
user picks there is carried out by the program before the turn's stream
starts (take_decision): confirm, try again, keep the previous version. What
he writes himself, in 「其他」 or typed, the course chat reads; a revision
is started only through revise_course, with his words verbatim. A turn that
ends with the course at review or failed — as read again at that moment —
without the questionnaire (and without starting a revision) gets it from
the program (program_card).

Every run of the build (the build, a retry, a revision) has one course card
in the conversation, carrying the run's id and kind (course_card): sent by
start_course_generation, by revise_course when the revision started, and by
the program on the turn the user picked 再试一次. When the history is
loaded each card gets how its run stands (with_runs), so each shows its own
run and the older ones stay on their result.

The requirements live on the slot table (槽位表,
ai_conversations.course_requirements_json; rules in
services/course_builder/slot_table.py). Every turn the SOP shows the table
as it stands; write_course_slots edits it; the hand-over reads it and
nothing else. The questionnaire knows none of this: which answer fills which
slot is recorded here, by 题号, after the user answered — the question's
text and the answer are always what the user submitted.

A turn never writes the table itself. Its edits are kept on the turn's
SlotState and merged onto the row's table when the turn is written
(conversation_service.persist_turn), so a turn that started before the
previous one was written undoes nothing. For the same reason the hand-over
reads the row's table and the submitted questionnaires again, right then,
and puts this turn's edits on top.

Tool handlers never raise for business failures; they return structured
statuses, as in services/conversation_tool_service.py.
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from ai import (
    ASK_COURSE_DECISION,
    READ_COURSE_OUTLINE,
    AIUseCase,
    ChatMessage,
    ToolBinding,
    ToolCall,
    ToolResult,
    ai_client,
    ask_course_decision_spec,
    render_template,
    revise_course_spec,
    start_course_generation_spec,
    tool_spec,
    write_course_slots_spec,
)
from ai.tools import ToolHandler
from core.database import AsyncSessionLocal
from core.errors import BusinessError
from schemas.course_build import BuildRunOut
from services import conversation_service, course_builder, course_library, questionnaire_service, tool_records
from services.conversation_tool_service import TurnToolContext, build_global_tools
from services.course_builder import (
    DEADLINE_NOT_AFTER_TODAY,
    MAX_REVISIONS,
    REQUIREMENTS_DOUBLED,
    REQUIREMENTS_INCOMPLETE,
    BuildView,
    CourseSettings,
    DecisionKind,
    HandOver,
)
from services.course_library import KnowledgeMapInput, SyllabusInput
from services.user_service import local_today

logger = logging.getLogger("lemma.course_conversation")

CARD_TYPE = "course_build"
# The assistant's text when the course card went out without a word.
CARD_FALLBACK_TEXT = "课程开始生成了，进度看下面的课程卡片。"
# The system message of a closing turn (ai_messages.tool_json).
EVENT_TYPE = "course_event"
# The closing turn's model may take this long (tools included).
CLOSING_LIMIT_S = 90.0

Stage = Literal["asking", "building", "review", "failed", "confirmed"]

_STEP_NAMES = {
    "draw_map": "画知识地图",
    "arrange_syllabus": "排课",
    "revise": "按意见修改",
}


# ---------- the slot table (槽位表) ----------


def submitted_questions(answer_tools: Sequence[dict[str, Any]]) -> list[course_builder.Question]:
    """Every question of the questionnaires the user submitted
    (questionnaire_answer tool_json, oldest first), under its 题号: "1.2" is
    the 2nd question of the 1st submitted questionnaire."""
    return [
        course_builder.Question(
            ref=f"{number}.{position}",
            key=f"{tool['questionnaireId']}:{question['id']}",
            title=question["title"],
            answers=tuple(tool.get("answers", {}).get(question["id"], [])),
        )
        for number, tool in enumerate(answer_tools, start=1)
        for position, question in enumerate(tool.get("questions", []), start=1)
    ]


@dataclass
class SlotState:
    """The slot table for one turn: the table as the conversation row held
    it when the turn started, the questions the user has answered (this
    turn's answer included), and the turn's edits so far. Nothing here
    touches the database; the turn's end merges `changes` onto the row."""

    table: course_builder.SlotTable
    questions: list[course_builder.Question]
    changes: course_builder.SlotChanges = field(default_factory=course_builder.SlotChanges)

    @property
    def view(self) -> course_builder.SlotTable:
        """The table as it stands now: the row's with this turn's edits."""
        return self.changes.onto(self.table)

    def text(self) -> str:
        return course_builder.slot_table_text(self.view, self.questions)

    def missing(self) -> list[str]:
        return course_builder.empty_slots(self.view, self.questions)


def slots_handler(state: SlotState) -> ToolHandler:
    """write_course_slots: check the call against the table as it stands,
    then note the edits on the turn's state. All or nothing."""

    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        changes, errors = course_builder.write_slots(
            state.view, state.questions, call.args, now=datetime.now(UTC).isoformat()
        )
        if errors:
            yield ToolResult(
                response={
                    "status": "invalid",
                    "errors": errors,
                    "instruction": render_template("course_slots_invalid"),
                },
                record={"status": "invalid", "errors": errors},
            )
            return
        state.changes = state.changes.then(changes)
        missing = state.missing()
        # Later turns are shown the status and what was still empty; the
        # table of the moment is left out (every turn is given the current one).
        yield ToolResult(
            response={"status": "ok", "missing": missing, "table": state.text()},
            record={"status": "ok", "missing": missing},
        )

    return handler


# ---------- where the conversation stands ----------


@dataclass(frozen=True)
class CourseTurn:
    """Where a course conversation stands for this turn. `slots` is the slot
    table of the turn; None once the course is confirmed (an ordinary chat
    from then on: no SOP, no table). `decision`: what the user picked in the
    decision questionnaire this turn answers. `words`: what he wrote himself
    this turn (the typed message, or his own words in 「其他」), the only
    words a revision can be started with."""

    settings: CourseSettings
    stage: Stage
    course_id: uuid.UUID | None
    build: BuildView | None
    slots: SlotState | None = None
    decision: course_builder.Decision | None = None
    words: str | None = None
    words_from: course_builder.RevisionSource = "typed"

    @property
    def has_syllabus(self) -> bool:
        return self.build is not None and self.build.step in ("revise", "review", "done")

    @property
    def decision_kind(self) -> DecisionKind | None:
        """The decision questionnaire this stage asks; None when nothing is
        for the user to decide."""
        return decision_kind_of(self.build)


def words_of(
    *, typed: str | None, decision: course_builder.Decision | None
) -> tuple[str | None, course_builder.RevisionSource]:
    """What the user wrote himself this turn, and where: the whole typed
    message, or the sentence he wrote in 「其他」 of a decision questionnaire
    (a fixed option picked: nothing)."""
    if decision is not None:
        return (decision.own_words if decision.choice == "own_words" else None), "questionnaire"
    return typed, "typed"


def _stage_of(build: BuildView) -> Stage:
    if build.status == "done":
        return "confirmed"
    if build.status == "running":
        return "building"
    if build.status == "failed":
        return "failed"
    return "review"


def decision_kind_of(build: BuildView | None) -> DecisionKind | None:
    """The decision questionnaire a build asks for as it stands: review once
    a version is ready, retry / revise_failed when the last run failed; None
    while a run is going on, once confirmed, or without a build."""
    if build is None:
        return None
    stage = _stage_of(build)
    if stage == "review":
        return "review"
    if stage == "failed":
        return "revise_failed" if build.step == "revise" else "retry"
    return None


async def build_now(*, user_id: uuid.UUID, course_id: uuid.UUID) -> BuildView | None:
    """The build as it stands right now; None once the course is gone."""
    try:
        async with AsyncSessionLocal() as db:
            return await course_builder.get_build(db, user_id=user_id, course_id=course_id)
    except course_library.CourseLibraryError:
        return None


async def _answers(
    db: AsyncSession, conversation_id: uuid.UUID, user_tool: dict[str, Any] | None
) -> list[dict[str, Any]]:
    """Every questionnaire the user submitted in the conversation — the whole
    conversation, not the history window — and the one this turn is
    submitting (written only when the turn ends)."""
    answers = await questionnaire_service.answers_in(db, conversation_id=conversation_id)
    return [*answers, *([user_tool] if user_tool is not None else [])]


async def resolve(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    settings_json: dict[str, Any],
    requirements_json: dict[str, Any] | None,
    user_tool: dict[str, Any] | None = None,
    typed: str | None = None,
    decision: course_builder.Decision | None = None,
) -> CourseTurn | None:
    """The course stage of an existing course conversation; None once its
    course was deleted (the conversation is an ordinary chat from then on).
    `requirements_json` is the slot table as the conversation row holds it;
    `user_tool` the questionnaire answer this turn submits, if any; `typed`
    the typed message; `decision` what was picked in a decision
    questionnaire this turn answers (already carried out)."""
    settings = CourseSettings.model_validate(settings_json)
    course_id = await course_builder.find_conversation_course(
        db, user_id=user_id, conversation_id=conversation_id
    )
    build = None
    stage: Stage = "asking"
    if course_id is not None:
        try:
            build = await course_builder.get_build(db, user_id=user_id, course_id=course_id)
        except course_library.CourseLibraryError:
            return None
        stage = _stage_of(build)
    slots = None
    if stage != "confirmed":
        questions = submitted_questions(await _answers(db, conversation_id, user_tool))
        slots = SlotState(table=dict(requirements_json or {}), questions=questions)
    words, words_from = words_of(typed=typed, decision=decision)
    return CourseTurn(
        settings=settings,
        stage=stage,
        course_id=course_id,
        build=build,
        slots=slots,
        decision=decision,
        words=words,
        words_from=words_from,  # type: ignore[arg-type]
    )


def new_course_turn(settings: CourseSettings) -> CourseTurn:
    """The first turn of a new course conversation: an empty table."""
    return CourseTurn(
        settings=settings, stage="asking", course_id=None, build=None, slots=SlotState(table={}, questions=[])
    )


def use_case(turn: CourseTurn) -> AIUseCase:
    return AIUseCase.TEXT_CHAT if turn.stage == "confirmed" else AIUseCase.COURSE_CHAT


def course_state(turn: CourseTurn) -> str:
    """现在的进度, for the SOP; on a turn answering a decision questionnaire,
    with what the program just did."""
    build = turn.build
    if build is None:
        return render_template("course_state_asking")
    if turn.stage == "building":
        if build.step == "revise":
            line = progress_revising(number=build.revisions_done + 1, request=build.revision_request or "")
        elif build.step == "review":
            line = progress_closing()
        else:
            line = progress_building(build.step)
    elif turn.stage == "failed":
        code = build.error.code if build.error else "unknown"
        if build.step == "revise":
            line = progress_revise_failed(code=code, request=build.revision_request or "")
        else:
            line = progress_failed(step=build.step, code=code)
    else:
        line = progress_review(done=build.revisions_done)
    if turn.decision is not None:
        line = f"{line}\n{just_now(turn.decision)}"
    return line


def sop_stage(turn: CourseTurn) -> "SopStage":
    return "asking" if turn.stage == "confirmed" else turn.stage  # type: ignore[return-value]


def prompt_vars(turn: CourseTurn) -> dict[str, str] | None:
    if turn.stage == "confirmed" or turn.slots is None:
        return None
    return {
        "settings": course_builder.settings_text(turn.settings),
        "course_state": course_state(turn),
        "slot_table": turn.slots.text(),
        "stage_guide": stage_guide(sop_stage(turn)),
    }


def slot_changes(turn: CourseTurn | None) -> tuple[dict[str, Any] | None, list[str]]:
    """This turn's edits to the slot table as persist_turn takes them:
    (keys to put, keys to remove); (None, []) when the turn edited nothing."""
    if turn is None or turn.slots is None or not turn.slots.changes:
        return None, []
    changes = turn.slots.changes
    return dict(changes.put), sorted(changes.remove)


# ---------- tools ----------


# What a turn says when revise_course started the revision and the model
# then said nothing, or failed: the turn is written all the same.
REVISION_STARTED_TEXT = "已经开始按你的意见修改了，大概一分钟，改好我告诉你。"


@dataclass
class TurnState:
    """What a course turn's tools did, read when the turn ends: whether a
    card went out (ctx), whether a revision started."""

    ctx: TurnToolContext
    user_id: uuid.UUID
    course_id: uuid.UUID | None
    # The course is handed over and not confirmed: when the turn ends the
    # build is read again, to see whether a decision questionnaire is due.
    watching: bool = False
    # The last run owed its closing turn when this turn started.
    closing_owed: bool = False
    # The user just picked 先不确认 / 先不试了: no questionnaire this turn.
    holding: bool = False
    revision_started: bool = False

    @property
    def acted_text(self) -> str | None:
        """Set once this turn's tools did something the conversation must
        show (a revision started): what the turn says when the model says
        nothing or fails, so that the turn is written."""
        return REVISION_STARTED_TEXT if self.revision_started else None

    async def close_owed(self) -> None:
        """This turn sent the decision questionnaire while the last run owed
        its closing turn: this turn is it."""
        if self.course_id is not None:
            async with AsyncSessionLocal() as db:
                await course_builder.close_by_turn(db, user_id=self.user_id, course_id=self.course_id)

    async def card_sent(self) -> None:
        """The course chat sent the decision questionnaire itself."""
        if self.closing_owed:
            self.closing_owed = False
            await self.close_owed()


def turn_tools(
    turn: CourseTurn,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    is_new: bool,
    user_tool: dict[str, Any] | None,
    launch: course_builder.Launch | None,
    card_sent: bool = False,
) -> tuple[list[ToolBinding], TurnState]:
    """Every tool of a course conversation's turn, sharing one card slot,
    and the turn's state. write_course_slots and start_course_generation are
    there only while asking; after the hand-over the slot table is closed
    and the generic questionnaire is no longer bound. On the turn right
    after the user picked 先不确认 / 先不试了 there is no ask_course_decision.
    `card_sent`: the program already sent this turn's card (the course card
    of the run 再试一次 started), so the slot is taken."""
    ctx = TurnToolContext(card_emitted=card_sent)
    state = TurnState(ctx=ctx, user_id=user_id, course_id=turn.course_id)
    linked = None if is_new else conversation_id
    outline = (
        _outline_handler(user_id=user_id, course_id=turn.course_id)
        if turn.has_syllabus and turn.course_id is not None
        else None
    )
    if turn.stage == "asking" and turn.slots is not None:
        bindings = build_global_tools(user_id=user_id, conversation_id=linked, ctx=ctx, questionnaire=True)
        bindings.append(
            ToolBinding(spec=write_course_slots_spec(course_builder.SLOTS), handler=slots_handler(turn.slots))
        )
        bindings.append(
            ToolBinding(
                spec=start_course_generation_spec(),
                handler=_start_handler(
                    ctx,
                    turn=turn,
                    slots=turn.slots,
                    user_id=user_id,
                    conversation_id=conversation_id,
                    is_new=is_new,
                    user_tool=user_tool,
                    launch=launch,
                ),
            )
        )
        return bindings, state
    bindings = build_global_tools(user_id=user_id, conversation_id=linked, ctx=ctx)
    state.watching = turn.stage in ("building", "review", "failed")
    state.holding = turn.decision is not None and turn.decision.choice == "hold"
    kind = turn.decision_kind
    if kind is None or turn.build is None or state.holding:
        if outline is not None:
            bindings.append(ToolBinding(spec=tool_spec(READ_COURSE_OUTLINE), handler=outline))
        return bindings, state
    state.closing_owed = turn.build.closing_owed

    async def start(words: str) -> dict[str, Any] | str:
        started = await _start_revision(
            user_id=user_id, course_id=turn.course_id, words=words, source=turn.words_from, launch=launch
        )
        state.revision_started = not isinstance(started, str)
        return started

    bindings += review_tools(
        ctx,
        kind=kind,
        words=turn.words,
        done=turn.build.revisions_done,
        start=start,
        outline=outline,
        failed_step=turn.build.step if kind == "retry" else None,
        on_sent=state.card_sent,
    )
    return bindings, state


async def _start_revision(
    *,
    user_id: uuid.UUID,
    course_id: uuid.UUID | None,
    words: str,
    source: course_builder.RevisionSource,
    launch: course_builder.Launch | None,
) -> dict[str, Any] | str:
    """The course card of the revision's run when it started; otherwise the
    code of why it did not."""
    if course_id is None or launch is None:
        return "no_launch"
    try:
        async with AsyncSessionLocal() as db:
            build = await course_builder.request_revision(
                db, user_id=user_id, course_id=course_id, words=words, source=source, launch=launch
            )
    except BusinessError as error:
        return error.code
    return course_card(course_id, run_id=build.run_id, kind=build.kind)


def _rejected(template: str, variables: dict[str, str] | None = None, **extra: Any) -> ToolResult:
    return ToolResult(response={"status": "rejected", **extra, "instruction": render_template(template, variables)})


def _error(code: str) -> ToolResult:
    return ToolResult(response={"status": "error", "instruction": render_template("course_start_error", {"code": code})})


def course_card(
    course_id: uuid.UUID, *, run_id: uuid.UUID | None, kind: course_builder.RunKind | None
) -> dict[str, Any]:
    """The course card (wire shape, also the message's tool_json): one run
    of the course's build — which run, and its kind (build, retry, revise).
    A conversation holds one per run; each shows its own run."""
    return {
        "type": CARD_TYPE,
        "courseId": str(course_id),
        "runId": str(run_id) if run_id is not None else None,
        "kind": kind,
    }


def _course_card(result: course_builder.HandOverResult, response: dict[str, Any]) -> ToolResult:
    return ToolResult(
        response=response,
        card=course_card(result.course_id, run_id=result.run_id, kind=result.kind),
        fallback_text=CARD_FALLBACK_TEXT,
    )


def _start_handler(
    ctx: TurnToolContext,
    *,
    turn: CourseTurn,
    slots: SlotState,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    is_new: bool,
    user_tool: dict[str, Any] | None,
    launch: course_builder.Launch | None,
) -> ToolHandler:
    """start_course_generation: no arguments. The table is read again from
    the row right here (with the questionnaires submitted so far), this
    turn's edits go on top, and course_builder.hand_over decides on that."""

    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        if ctx.card_emitted:
            yield ToolResult(response={"status": "rejected", "reason": render_template("tool_one_card")})
            return
        if is_new:
            # The conversation row is written when this turn ends.
            yield _rejected("course_start_first_turn")
            return
        if launch is None:
            yield _error("no_launch")
            return
        try:
            async with AsyncSessionLocal() as db:
                if turn.stage == "asking":
                    slots.table = await conversation_service.course_requirements(db, conversation_id=conversation_id)
                    slots.questions = submitted_questions(await _answers(db, conversation_id, user_tool))
                original = await conversation_service.first_user_message(db, conversation_id=conversation_id)
                today = await local_today(db, user_id=user_id)
                result = await course_builder.hand_over(
                    db,
                    user_id=user_id,
                    request=HandOver(
                        conversation_id=conversation_id,
                        original_request=original or "",
                        settings=turn.settings,
                        table=slots.view,
                        questions=slots.questions,
                    ),
                    today=today,
                    launch=launch,
                )
        except course_builder.CourseBuilderError as error:
            if error.code == REQUIREMENTS_INCOMPLETE:
                missing = error.problems
                instruction = render_template("course_start_rejected", {"missing": "、".join(missing)})
                # Later turns are shown what was missing, not the table of the moment.
                yield ToolResult(
                    response={"status": "rejected", "missing": missing, "table": slots.text(), "instruction": instruction},
                    record={"status": "rejected", "missing": missing, "instruction": instruction},
                )
            elif error.code == REQUIREMENTS_DOUBLED:
                yield _rejected("course_start_doubled", {"problems": "；".join(error.problems)})
            elif error.code == DEADLINE_NOT_AFTER_TODAY:
                yield _rejected("course_start_deadline")
            else:
                yield _error(error.code)
            return
        except BusinessError as error:
            yield _error(error.code)
            return
        ctx.card_emitted = True
        if result.started:
            yield _course_card(result, {"status": "started", "instruction": render_template("course_start_started")})
        else:
            yield _course_card(
                result, {"status": "already_started", "instruction": render_template("course_start_already")}
            )

    return handler


def _outline_handler(*, user_id: uuid.UUID, course_id: uuid.UUID) -> ToolHandler:
    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        async with AsyncSessionLocal() as db:
            syllabus = await course_library.get_syllabus(
                db, user_id=user_id, course_id=course_id, include_deleted=False
            )
        if syllabus is None or not syllabus.chapters:
            yield ToolResult(response={"status": "no_outline"})
            return
        yield ToolResult(
            response={
                "status": "ok",
                "name": syllabus.name,
                "chapters": [
                    {
                        "name": chapter.name,
                        "units": [
                            {
                                "name": unit.name,
                                "lessons": [
                                    {
                                        "number": lesson.number,
                                        "title": lesson.title,
                                        "goal": lesson.goal,
                                        "points": [point.name for point in lesson.points],
                                    }
                                    for lesson in unit.lessons
                                ],
                            }
                            for unit in chapter.units
                        ],
                    }
                    for chapter in syllabus.chapters
                ],
            },
            # Later turns are shown that the outline was read, not the outline.
            record={"status": "ok", "name": syllabus.name, "note": render_template("tool_record_outline_read")},
        )

    return handler


# ---------- 过目 and 修改: what the course chat is told ----------

# The parts of the SOP (course_stage_<name>.txt): one per stage.
SopStage = Literal["asking", "building", "review", "failed"]
# A revision's words: at most this long (a typed message; 「其他」 is shorter).
MAX_REVISION_CHARS = 2000


def stage_guide(stage: SopStage) -> str:
    """The part of the SOP for the stage the conversation is in."""
    return render_template(f"course_stage_{stage}")


def revisions_line(done: int) -> str:
    if done <= 0:
        return render_template("course_revisions_none", {"limit": str(MAX_REVISIONS)})
    if done >= MAX_REVISIONS:
        return render_template("course_revisions_used_up", {"limit": str(MAX_REVISIONS)})
    return render_template("course_revisions_some", {"done": str(done), "left": str(MAX_REVISIONS - done)})


def progress_building(step: str) -> str:
    return render_template("course_progress_building", {"step": _STEP_NAMES.get(step, step)})


def progress_closing() -> str:
    return render_template("course_progress_closing")


def progress_revising(*, number: int, request: str) -> str:
    return render_template(
        "course_progress_revising", {"number": str(number), "limit": str(MAX_REVISIONS), "request": request}
    )


def progress_review(*, done: int) -> str:
    return render_template("course_progress_review", {"revisions": revisions_line(done)})


def progress_failed(*, step: str, code: str) -> str:
    return render_template("course_progress_failed", {"step": _STEP_NAMES.get(step, step), "code": code})


def progress_revise_failed(*, code: str, request: str) -> str:
    return render_template("course_progress_revise_failed", {"code": code, "request": request})


def just_now(decision: course_builder.Decision) -> str:
    """The line added to the progress on the turn the user answered a
    decision questionnaire: what the program just did, or didn't."""
    if decision.choice == "retry":
        return render_template("course_just_retried")
    if decision.choice == "keep_previous":
        return render_template("course_just_kept")
    if decision.choice == "own_words":
        return render_template("course_just_wrote")
    return render_template("course_just_held", {"option": decision.option or ""})


def confirmed_note(*, name: str, settings: CourseSettings) -> str:
    """The note of the turn right after 确认 (the course is confirmed and,
    with a schedule, placed into it)."""
    if settings.schedule is None:
        schedule = render_template("course_schedule_not_placed")
    else:
        schedule = render_template("course_schedule_placed", {"schedule": course_builder.schedule_text(settings)})
    return render_template("course_confirmed_note", {"name": name, "schedule": schedule})


def event_ready(syllabus: SyllabusInput, knowledge_map: KnowledgeMapInput, settings: CourseSettings) -> str:
    """系统通知: the course is ready for review."""
    if settings.schedule is None:
        schedule = render_template("course_schedule_none_on_confirm")
    else:
        schedule = render_template("course_schedule_on_confirm", {"schedule": course_builder.schedule_text(settings)})
    return render_template(
        "course_event_ready",
        {"outline": course_builder.outline_text(syllabus, len(knowledge_map.points)), "schedule": schedule},
    )


def _unmet(lines: Sequence[str]) -> str:
    return "；".join(lines) if lines else "（无）"


def event_revised(
    *,
    number: int,
    request: str,
    diff: str,
    unmet: Sequence[str],
    syllabus: SyllabusInput,
    knowledge_map: KnowledgeMapInput,
) -> str:
    """系统通知: the n-th revision changed the course. `diff`: what changed
    against the version before (course_builder.diff_text, kept with the
    request when it was written); the outline is the version now."""
    return render_template(
        "course_event_revised",
        {
            "number": str(number),
            "left": str(max(MAX_REVISIONS - number, 0)),
            "request": request,
            "diff": diff,
            "unmet": _unmet(unmet),
            "outline": course_builder.outline_text(syllabus, len(knowledge_map.points)),
        },
    )


def event_unchanged(*, done: int, request: str, unmet: Sequence[str]) -> str:
    """系统通知: a revision that changed nothing (not counted)."""
    return render_template(
        "course_event_unchanged",
        {"left": str(max(MAX_REVISIONS - done, 0)), "request": request, "unmet": _unmet(unmet)},
    )


def event_failed(*, step: str, code: str, has_map: bool) -> str:
    """系统通知: the build failed at a step."""
    content = render_template("course_content_map_only" if has_map else "course_content_none")
    return render_template(
        "course_event_failed", {"step": _STEP_NAMES.get(step, step), "code": code, "content": content}
    )


def event_revise_failed(*, code: str, request: str) -> str:
    """系统通知: a revision failed; the previous version is still there."""
    return render_template("course_event_revise_failed", {"code": code, "request": request})


# ---------- 过目 and 修改: the two tools ----------

def decision_fallback_text(kind: DecisionKind, *, failed_step: str | None = None) -> str:
    """The assistant's text when a decision questionnaire went out without a
    word. A failed build says the step it stopped at (`failed_step`)."""
    if kind == "review":
        return "课程好了，请看下面的问卷：确认，或者写下想怎么改。"
    if kind == "revise_failed":
        return f"这次修改没有成功，停在「{_STEP_NAMES['revise']}」这一步，课程还是上一版。要不要再试一次，请看下面的问卷。"
    if failed_step is None:
        raise ValueError("a failed build's fallback text needs the step it stopped at")
    return f"课程这次没有生成成功，停在「{_STEP_NAMES.get(failed_step, failed_step)}」这一步。要不要再试一次，请看下面的问卷。"


# The request verbatim -> the course card of the run that started, or the
# code of why none did.
RevisionStart = Callable[[str], Awaitable[dict[str, Any] | str]]


def decision_card(kind: DecisionKind) -> tuple[dict[str, Any], dict[str, Any]]:
    """The decision questionnaire's card and what its sending returns."""
    questions, errors = questionnaire_service.parse_questions(course_builder.decision_args(kind))
    assert not errors, errors
    card = questionnaire_service.make_card(questions)
    return card, {"status": "sent", "kind": kind, "questionnaireId": card["questionnaireId"]}


def decision_handler(
    ctx: TurnToolContext,
    *,
    kind: DecisionKind | None,
    failed_step: str | None = None,
    on_sent: Callable[[], Awaitable[None]] | None = None,
) -> ToolHandler:
    """ask_course_decision: the program's fixed questionnaire for where the
    course stands (`kind`; None when nothing is to be decided), sent as an
    ordinary questionnaire card. Its return carries the questionnaire id, so
    the answer is known to come from this tool. `failed_step`: where a failed
    build stopped (kind retry); `on_sent` runs once it went out."""

    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        if ctx.card_emitted:
            yield ToolResult(response={"status": "rejected", "reason": render_template("tool_one_card")})
            return
        if kind is None:
            yield _rejected("course_decision_not_needed")
            return
        card, response = decision_card(kind)
        ctx.card_emitted = True
        if on_sent is not None:
            await on_sent()
        yield ToolResult(
            response=response,
            card=card,
            end_turn=True,
            fallback_text=decision_fallback_text(kind, failed_step=failed_step),
        )

    return handler


def revise_handler(ctx: TurnToolContext, *, words: str | None, done: int, start: RevisionStart) -> ToolHandler:
    """revise_course: no arguments. `words` is what the user wrote himself
    this turn (his typed message, or his own words in 「其他」), handed to the
    revision verbatim; `done` the revisions that changed something so far.
    A revision that started sends the course card of its run, so it takes
    the turn's one card: on a turn that already has a card it is refused
    before anything starts."""

    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        if not words:
            yield _rejected("course_revise_no_words")
            return
        if len(words) > MAX_REVISION_CHARS:
            yield _rejected("course_revise_too_long", {"limit": str(MAX_REVISION_CHARS)})
            return
        if done >= MAX_REVISIONS:
            yield _rejected("course_revise_used_up", {"limit": str(MAX_REVISIONS)})
            return
        if ctx.card_emitted:
            yield _rejected("course_revise_one_card")
            return
        started = await start(words)
        if isinstance(started, str):
            yield ToolResult(
                response={"status": "error", "instruction": render_template("course_revise_error", {"code": started})}
            )
            return
        ctx.card_emitted = True
        yield ToolResult(
            response={"status": "started", "instruction": render_template("course_revise_started")},
            card=started,
            fallback_text=REVISION_STARTED_TEXT,
        )

    return handler


def review_tools(
    ctx: TurnToolContext,
    *,
    kind: DecisionKind | None,
    words: str | None,
    done: int,
    start: RevisionStart,
    outline: ToolHandler | None,
    failed_step: str | None = None,
    on_sent: Callable[[], Awaitable[None]] | None = None,
) -> list[ToolBinding]:
    """The course tools of a turn at review or failed: the outline when
    there is a syllabus, the decision questionnaire, and revise_course when
    the user wrote something himself this turn (and the course is at review)."""
    bindings = []
    if outline is not None:
        bindings.append(ToolBinding(spec=tool_spec(READ_COURSE_OUTLINE), handler=outline))
    decide = decision_handler(ctx, kind=kind, failed_step=failed_step, on_sent=on_sent)
    bindings.append(ToolBinding(spec=ask_course_decision_spec(), handler=decide))
    if kind == "review" and words is not None:
        revise = revise_handler(ctx, words=words, done=done, start=start)
        bindings.append(ToolBinding(spec=revise_course_spec(), handler=revise))
    return bindings


# ---------- the end of a turn: the program's questionnaire ----------


async def program_card(state: TurnState, *, step: int, at: int) -> tuple[dict[str, Any], dict[str, Any], str] | None:
    """A turn that ends with the course at review or failed, without a card
    and without having started a revision, gets the decision questionnaire
    from the program — except right after the user picked 先不确认 /
    先不试了. Where the course stands is read again right here, not taken
    from the turn's start: a run may have ended while the turn was going on,
    and its closing turn's questionnaire, written before this turn's answer,
    is closed by it. Returns the card, its tool record entry (as if the
    course chat had sent it, at `step` / `at` of the turn) and its fallback
    sentence; None when not due."""
    if not state.watching or state.course_id is None:
        return None
    if state.ctx.card_emitted or state.revision_started or state.holding:
        return None
    build = await build_now(user_id=state.user_id, course_id=state.course_id)
    kind = decision_kind_of(build)
    if build is None or kind is None:
        return None
    card, response = decision_card(kind)
    state.ctx.card_emitted = True
    if build.closing_owed:
        await state.close_owed()
    entry = {"tool": ASK_COURSE_DECISION, "args": {}, "result": response, "step": step, "at": at}
    return card, entry, decision_fallback_text(kind, failed_step=build.step if kind == "retry" else None)


# ---------- answering a decision questionnaire: the program acts ----------


@dataclass(frozen=True)
class TakenDecision:
    """What the user picked in a decision questionnaire, carried out when it
    is one the program acts on. `note`: the system prompt's addition for the
    turn (after 确认); `fallback_text`: what the turn says when the model
    fails, since something was done (None: nothing was); `card`: the course
    card of the run 再试一次 started, which the program sends before the
    model speaks."""

    kind: DecisionKind
    decision: course_builder.Decision
    note: str | None = None
    fallback_text: str | None = None
    card: dict[str, Any] | None = None


def decision_of(call: dict[str, Any] | None) -> DecisionKind | None:
    """The decision questionnaire's kind, when the card was sent by
    ask_course_decision (its tool record says so); None for any other."""
    if not call or call.get("tool") != ASK_COURSE_DECISION:
        return None
    kind = (call.get("result") or {}).get("kind")
    return kind if kind in course_builder.DECISIONS else None


def executed_text(kind: DecisionKind, decision: course_builder.Decision, settings: CourseSettings) -> str:
    """What the turn says when the model fails after the program carried
    out what the user picked. 再试一次 starts the build again, or the
    revision, by the questionnaire it was picked in."""
    if decision.choice == "confirm":
        return "已经确认，课程排进日程了。" if settings.schedule is not None else "已经确认，课程定下来了。这门课不排期。"
    if decision.choice == "retry":
        return "已经重新开始修改。" if kind == "revise_failed" else "已经重新开始生成。"
    return "好的，这次不改了，课程还是上一版。"


async def take_decision(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    settings_json: dict[str, Any],
    card: dict[str, Any],
    call: dict[str, Any] | None,
    answers: dict[str, list[str]],
    launch: course_builder.Launch | None,
) -> TakenDecision | None:
    """Before the turn's stream: the answer to a questionnaire sent by
    ask_course_decision is read against the fixed options, and confirm, try
    again or keep the previous version is carried out right here (refused
    with resource_busy / step_mismatch: nothing is written and the
    questionnaire stays open). None for any other questionnaire."""
    kind = decision_of(call)
    if kind is None:
        return None
    question = card["questions"][0]["id"]
    decision = course_builder.read_decision(kind, answers.get(question, []))
    if not decision.executes:
        return TakenDecision(kind=kind, decision=decision)
    course_id = await course_builder.find_conversation_course(db, user_id=user_id, conversation_id=conversation_id)
    if course_id is None or launch is None:
        raise course_builder.CourseBuilderError(course_builder.STEP_MISMATCH)
    today = await local_today(db, user_id=user_id)
    build = await course_builder.decide(
        db, user_id=user_id, course_id=course_id, kind=kind, choice=decision.choice, today=today, launch=launch
    )
    settings = CourseSettings.model_validate(settings_json)
    note = None
    if decision.choice == "confirm":
        info = await course_library.get_course(db, user_id=user_id, course_id=course_id)
        note = confirmed_note(name=(info.name if info is not None else None) or "", settings=settings)
    card = course_card(course_id, run_id=build.run_id, kind=build.kind) if decision.choice == "retry" else None
    return TakenDecision(
        kind=kind, decision=decision, note=note, fallback_text=executed_text(kind, decision, settings), card=card
    )


# ---------- the course cards and 系统通知 of a loaded history ----------


def course_event(course_id: uuid.UUID, *, event: course_builder.ClosingEvent, run_id: uuid.UUID) -> dict[str, Any]:
    """The tool_json of a closing turn's system message: which run it is
    about. For ready and revised that run produced a version of the course,
    and the page shows the version under the closing answer."""
    return {"type": EVENT_TYPE, "courseId": str(course_id), "event": event, "runId": str(run_id)}


async def with_runs(
    db: AsyncSession, *, user_id: uuid.UUID, tools: Sequence[dict[str, Any] | None]
) -> list[dict[str, Any] | None]:
    """The tool_json of a conversation's messages (one entry per message)
    with the run attached as `run` (wire shape) to each course card and each
    系统通知 of the course: how that run of the build stands — so every
    card shows its own run, the older ones stay on their result, and a
    version (the run of a ready / revised notification) says where it stands
    now. `run` is None when the run isn't recorded, or the course is gone.
    Other tools come back unchanged; a conversation without either costs
    nothing."""
    out = list(tools)
    cards = [
        index
        for index, tool in enumerate(tools)
        if isinstance(tool, dict) and tool.get("type") in (CARD_TYPE, EVENT_TYPE)
    ]
    runs: dict[str, dict[str, dict[str, Any]]] = {}  # course id -> run id -> run
    for index in cards:
        tool = tools[index]
        assert tool is not None
        course = str(tool.get("courseId"))
        if course not in runs:
            runs[course] = await _runs_of(db, user_id=user_id, course=course)
        out[index] = {**tool, "run": runs[course].get(str(tool.get("runId")))}
    return out


async def _runs_of(db: AsyncSession, *, user_id: uuid.UUID, course: str) -> dict[str, dict[str, Any]]:
    try:
        build = await course_builder.get_build(db, user_id=user_id, course_id=uuid.UUID(course))
    except (ValueError, course_library.CourseLibraryError):
        return {}
    return {
        str(run.run_id): BuildRunOut.model_validate(run.model_dump()).model_dump(mode="json", by_alias=True)
        for run in build.runs
    }


# ---------- the closing turn (run by the build's task) ----------


def closing_fallback_text(
    closing: course_builder.Closing, syllabus: SyllabusInput | None, *, kind: DecisionKind
) -> str:
    """What the closing turn says when its model failed."""
    if closing.event in ("ready", "revised") and syllabus is not None:
        size = f"《{syllabus.name}》，{len(syllabus.chapters)} 章、{course_builder.lesson_count(syllabus)} 节课"
        if closing.event == "ready":
            return f"课程生成好了：{size}。请看下面的问卷：确认，或者写下想怎么改。"
        return f"按你的意见改好了，现在是{size}。请看下面的问卷：确认，或者写下想怎么改。"
    if closing.event == "unchanged":
        reasons = "；".join(closing.revision.unmet) if closing.revision else ""
        why = f"原因：{reasons.rstrip('。')}。" if reasons else ""
        return f"这次没有改动，课程还是原来那一版。{why}请看下面的问卷。"
    return decision_fallback_text(kind, failed_step=closing.step)


def _event_text(
    closing: course_builder.Closing,
    *,
    settings: CourseSettings,
    syllabus: SyllabusInput | None,
    knowledge_map: KnowledgeMapInput | None,
) -> str:
    revision = closing.revision
    request = revision.words if revision is not None else ""
    if closing.event in ("ready", "revised") and (syllabus is None or knowledge_map is None):
        raise ValueError("the course has no syllabus to tell about")
    if closing.event == "ready":
        assert syllabus is not None and knowledge_map is not None
        return event_ready(syllabus, knowledge_map, settings)
    if closing.event == "revised":
        assert syllabus is not None and knowledge_map is not None and revision is not None
        return event_revised(
            number=revision.number or closing.revisions_done,
            request=request,
            diff=revision.diff or "",
            unmet=revision.unmet,
            syllabus=syllabus,
            knowledge_map=knowledge_map,
        )
    if closing.event == "unchanged":
        return event_unchanged(done=closing.revisions_done, request=request, unmet=revision.unmet if revision else [])
    if closing.event == "revise_failed":
        return event_revise_failed(code=closing.code or "unknown", request=request)
    return event_failed(step=closing.step or "draw_map", code=closing.code or "unknown", has_map=closing.has_map)


def _closing_progress(closing: course_builder.Closing) -> str:
    code = closing.code or "unknown"
    request = closing.revision.words if closing.revision is not None else ""
    if closing.event == "failed":
        return progress_failed(step=closing.step or "draw_map", code=code)
    if closing.event == "revise_failed":
        return progress_revise_failed(code=code, request=request)
    return progress_review(done=closing.revisions_done)


async def _course_now(
    db: AsyncSession, *, user_id: uuid.UUID, course_id: uuid.UUID
) -> tuple[SyllabusInput | None, KnowledgeMapInput | None]:
    """The version in the course library, by name."""
    stored_map = await course_library.get_knowledge_map(db, user_id=user_id, course_id=course_id)
    stored = await course_library.get_syllabus(db, user_id=user_id, course_id=course_id)
    knowledge_map = None
    if stored_map is not None and stored_map.points:
        knowledge_map = KnowledgeMapInput(points=[p.name for p in stored_map.points], edges=[])
    syllabus = None
    if stored is not None and stored.chapters:
        syllabus = SyllabusInput.model_validate(
            {
                "name": stored.name or "",
                "chapters": [
                    {
                        "name": chapter.name,
                        "units": [
                            {
                                "name": unit.name,
                                "lessons": [
                                    {"title": lesson.title, "goal": lesson.goal, "points": [p.name for p in lesson.points]}
                                    for lesson in unit.lessons
                                ],
                            }
                            for unit in chapter.units
                        ],
                    }
                    for chapter in stored.chapters
                ],
            }
        )
    return syllabus, knowledge_map


async def _write_nothing(db: AsyncSession) -> None:
    return None


async def close_turn(closing: course_builder.Closing) -> course_builder.WriteClosing:
    """收尾轮 (course_builder.Close): the course chat is handed the 系统通知
    of how the run went, in the user's place after the conversation so far,
    with the stage's SOP and tools, and answers — no database held while
    it does. The questionnaire it should send is sent by the program when it
    didn't; when the model fails, a fallback sentence is said instead. The
    answer is always written: the returned function writes the system
    message and the answer in the scope that ends the run."""
    kind: DecisionKind = (
        "review"
        if closing.event in ("ready", "revised", "unchanged")
        else ("revise_failed" if closing.event == "revise_failed" else "retry")
    )
    async with AsyncSessionLocal() as db:
        conversation = await conversation_service.get_owned_conversation(
            db, user_id=closing.user_id, conversation_id=closing.conversation_id
        )
        if conversation is None or conversation.course_settings_json is None:
            return _write_nothing
        settings = CourseSettings.model_validate(conversation.course_settings_json)
        rows = await conversation_service.load_recent_history(db, conversation_id=closing.conversation_id)
        answers = await questionnaire_service.answers_in(db, conversation_id=closing.conversation_id)
        syllabus, knowledge_map = await _course_now(db, user_id=closing.user_id, course_id=closing.course_id)
        slots = SlotState(table=dict(conversation.course_requirements_json or {}), questions=submitted_questions(answers))
    notification = _event_text(closing, settings=settings, syllabus=syllabus, knowledge_map=knowledge_map)
    prompt_variables = {
        "settings": course_builder.settings_text(settings),
        "course_state": _closing_progress(closing),
        "slot_table": slots.text(),
        "stage_guide": stage_guide("review" if kind == "review" else "failed"),
    }
    ctx = TurnToolContext()
    outline = _outline_handler(user_id=closing.user_id, course_id=closing.course_id) if syllabus is not None else None

    async def no_revision(words: str) -> str | None:
        return "not_now"

    tools = [
        *build_global_tools(user_id=closing.user_id, conversation_id=closing.conversation_id, ctx=ctx),
        *review_tools(
            ctx,
            kind=kind,
            words=None,
            done=closing.revisions_done,
            start=no_revision,
            outline=outline,
            failed_step=closing.step if kind == "retry" else None,
        ),
    ]
    calls: list[dict[str, Any]] = []
    parts: list[str] = []
    card: dict[str, Any] | None = None
    card_fallback: str | None = None
    raw_parts: dict[str, Any] | None = None
    failed = False
    try:
        async with asyncio.timeout(CLOSING_LIMIT_S):
            async for chunk in ai_client.stream_chat(
                AIUseCase.COURSE_CHAT,
                [*tool_records.history(rows), ChatMessage(role="user", content=notification)],
                user_id=str(closing.user_id),
                conversation_id=str(closing.conversation_id),
                prompt_vars=prompt_variables,
                tools=tool_records.recording(tools, calls),
            ):
                if chunk.kind == "delta" and chunk.text:
                    parts.append(chunk.text)
                elif chunk.kind == "tool" and chunk.tool:
                    card, card_fallback = chunk.tool, chunk.fallback_text
                elif chunk.kind == "done":
                    raw_parts = chunk.raw_parts
                elif chunk.kind == "error":
                    failed = True
    except Exception:  # noqa: BLE001 — a timeout or a broken model: the fallback sentence is written instead
        logger.exception("closing turn of course %s failed", closing.course_id)
        failed = True
    said = "" if failed else "".join(parts)
    if card is None:
        card, response = decision_card(kind)
        steps = [entry.get("step", 1) for entry in calls]
        calls.append({"tool": ASK_COURSE_DECISION, "args": {}, "result": response, "step": max(steps, default=0) + 1, "at": len(said)})
    text = said or (card_fallback if not failed and card_fallback else closing_fallback_text(closing, syllabus, kind=kind))
    log = tool_records.log_of(calls, silent=not said)
    event_tool = course_event(closing.course_id, event=closing.event, run_id=closing.run_id)

    async def write(db: AsyncSession) -> None:
        await conversation_service.add_closing(
            db,
            conversation_id=closing.conversation_id,
            system_text=notification,
            system_tool=event_tool,
            assistant_text=text,
            assistant_tool=card,
            tool_log=log,
            raw_parts=None if failed else raw_parts,
        )

    return write
