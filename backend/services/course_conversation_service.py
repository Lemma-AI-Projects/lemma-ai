"""课程生成模式: a conversation that settles a course's requirements and hands
the course over to the course builder.

A conversation is in course mode when it started with course settings
(ai_conversations.course_settings_json, written with the conversation row).
Where it stands is derived on every turn, never stored:
- asking   — no course yet: the course chat (COURSE_CHAT: the chat prompt plus
             the SOP) with the questionnaire, write_course_slots and
             start_course_generation;
- building — the course was handed over and isn't confirmed: the same SOP,
             told the build's progress; the slot table is shown and can no
             longer be written; start_course_generation answers
             already_started with the course card again;
- confirmed — an ordinary chat that keeps read_course_outline;
- the course deleted — an ordinary chat (resolve returns None).
read_course_outline is bound once the course has a syllabus.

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

import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy.ext.asyncio import AsyncSession

from ai import (
    READ_COURSE_OUTLINE,
    AIUseCase,
    ToolBinding,
    ToolCall,
    ToolResult,
    render_template,
    start_course_generation_spec,
    tool_spec,
    write_course_slots_spec,
)
from ai.tools import ToolHandler
from core.database import AsyncSessionLocal
from core.errors import BusinessError
from services import conversation_service, course_builder, course_library, questionnaire_service
from services.conversation_tool_service import TurnToolContext, build_global_tools
from services.course_builder import (
    DEADLINE_NOT_AFTER_TODAY,
    REQUIREMENTS_DOUBLED,
    REQUIREMENTS_INCOMPLETE,
    BuildView,
    CourseSettings,
    HandOver,
)
from services.user_service import local_today

CARD_TYPE = "course_build"
# The assistant's text when the course card went out without a word.
CARD_FALLBACK_TEXT = "课程开始生成了，进度看下面的课程卡片。"

Stage = Literal["asking", "building", "confirmed"]

_STEP_NAMES = {
    "draw_map": "画知识地图",
    "arrange_syllabus": "排课",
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
    from then on: no SOP, no table)."""

    settings: CourseSettings
    stage: Stage
    course_id: uuid.UUID | None
    build: BuildView | None
    slots: SlotState | None = None

    @property
    def has_syllabus(self) -> bool:
        return self.build is not None and self.build.step in ("review", "done")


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
) -> CourseTurn | None:
    """The course stage of an existing course conversation; None once its
    course was deleted (the conversation is an ordinary chat from then on).
    `requirements_json` is the slot table as the conversation row holds it;
    `user_tool` the questionnaire answer this turn submits, if any."""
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
        stage = "confirmed" if build.status == "done" else "building"
    slots = None
    if stage != "confirmed":
        questions = submitted_questions(await _answers(db, conversation_id, user_tool))
        slots = SlotState(table=dict(requirements_json or {}), questions=questions)
    return CourseTurn(settings=settings, stage=stage, course_id=course_id, build=build, slots=slots)


def new_course_turn(settings: CourseSettings) -> CourseTurn:
    """The first turn of a new course conversation: an empty table."""
    return CourseTurn(
        settings=settings, stage="asking", course_id=None, build=None, slots=SlotState(table={}, questions=[])
    )


def use_case(turn: CourseTurn) -> AIUseCase:
    return AIUseCase.TEXT_CHAT if turn.stage == "confirmed" else AIUseCase.COURSE_CHAT


def course_state(turn: CourseTurn) -> str:
    """现在的进度, for the SOP."""
    build = turn.build
    if build is None:
        return render_template("course_state_asking")
    step = _STEP_NAMES.get(build.step, build.step)
    if build.status == "running":
        return render_template("course_state_running", {"step": step})
    if build.status == "failed":
        code = build.error.code if build.error else "unknown"
        return render_template("course_state_failed", {"step": step, "code": code})
    return render_template("course_state_review")


def prompt_vars(turn: CourseTurn) -> dict[str, str] | None:
    if turn.stage == "confirmed" or turn.slots is None:
        return None
    return {
        "settings": course_builder.settings_text(turn.settings),
        "course_state": course_state(turn),
        "slot_table": turn.slots.text(),
    }


def slot_changes(turn: CourseTurn | None) -> tuple[dict[str, Any] | None, list[str]]:
    """This turn's edits to the slot table as persist_turn takes them:
    (keys to put, keys to remove); (None, []) when the turn edited nothing."""
    if turn is None or turn.slots is None or not turn.slots.changes:
        return None, []
    changes = turn.slots.changes
    return dict(changes.put), sorted(changes.remove)


# ---------- tools ----------


def turn_tools(
    turn: CourseTurn,
    *,
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    is_new: bool,
    user_tool: dict[str, Any] | None,
    launch: course_builder.Launch | None,
) -> list[ToolBinding]:
    """Every tool of a course conversation's turn, sharing one card slot.
    write_course_slots is there only while asking: once handed over, the
    slot table is closed."""
    ctx = TurnToolContext()
    linked = None if is_new else conversation_id
    if turn.stage == "confirmed" or turn.slots is None:
        bindings = build_global_tools(user_id=user_id, conversation_id=linked, ctx=ctx)
    else:
        bindings = build_global_tools(user_id=user_id, conversation_id=linked, ctx=ctx, questionnaire=True)
        if turn.stage == "asking":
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
    if turn.has_syllabus and turn.course_id is not None:
        bindings.append(
            ToolBinding(
                spec=tool_spec(READ_COURSE_OUTLINE),
                handler=_outline_handler(user_id=user_id, course_id=turn.course_id),
            )
        )
    return bindings


def _rejected(template: str, variables: dict[str, str] | None = None, **extra: Any) -> ToolResult:
    return ToolResult(response={"status": "rejected", **extra, "instruction": render_template(template, variables)})


def _error(code: str) -> ToolResult:
    return ToolResult(response={"status": "error", "instruction": render_template("course_start_error", {"code": code})})


def _course_card(course_id: uuid.UUID, response: dict[str, Any]) -> ToolResult:
    return ToolResult(
        response=response,
        card={"type": CARD_TYPE, "courseId": str(course_id)},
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
            yield _course_card(
                result.course_id, {"status": "started", "instruction": render_template("course_start_started")}
            )
        else:
            yield _course_card(
                result.course_id,
                {"status": "already_started", "instruction": render_template("course_start_already")},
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
