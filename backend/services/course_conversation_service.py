"""课程生成模式: a conversation that settles a course's requirements and hands
the course over to the course builder.

A conversation is in course mode when it started with course settings
(ai_conversations.course_settings_json, written with the conversation row).
Where it stands is derived on every turn, never stored:
- asking   — no course yet: the course chat (COURSE_CHAT: the chat prompt plus
             the SOP) with the questionnaire (each question may name one of
             the six slots) and start_course_generation;
- building — the course was handed over and isn't confirmed: the same, the SOP
             told the build's progress; start_course_generation answers
             already_started with the course card again;
- confirmed — an ordinary chat that keeps read_course_outline;
- the course deleted — an ordinary chat (resolve returns None).
read_course_outline is bound once the course has a syllabus.

The hand-over takes the questionnaire answers from what the user submitted:
every answering message of the conversation, plus the one this turn is
answering (written to the database only when the turn ends). The written
pairs come from the model. course_builder.hand_over checks the six slots and
creates the course in one transaction.

Tool handlers never raise for business failures; they return structured
statuses, as in services/conversation_tool_service.py.
"""

import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import TypeAdapter, ValidationError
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
)
from ai.tools import ToolHandler
from core.database import AsyncSessionLocal
from core.errors import BusinessError
from services import conversation_service, course_builder, course_library, questionnaire_service
from services.conversation_tool_service import TurnToolContext, build_global_tools
from services.course_builder import (
    DEADLINE_NOT_AFTER_TODAY,
    REQUIREMENTS_INCOMPLETE,
    AnsweredQuestion,
    BuildView,
    CourseSettings,
    HandOver,
    StatedPair,
)
from services.user_service import local_today

CARD_TYPE = "course_build"
# The assistant's text when the course card went out without a word.
CARD_FALLBACK_TEXT = "课程开始生成了，进度看下面的课程卡片。"

Stage = Literal["asking", "building", "confirmed"]

_STEP_NAMES = {
    "draw_map": "画知识地图",
    "cross_check_map": "核对知识地图",
    "arrange_syllabus": "排课",
}
_WRITTEN = TypeAdapter(list[StatedPair])


@dataclass(frozen=True)
class CourseTurn:
    """Where a course conversation stands for this turn."""

    settings: CourseSettings
    stage: Stage
    course_id: uuid.UUID | None
    build: BuildView | None

    @property
    def has_syllabus(self) -> bool:
        return self.build is not None and self.build.step in ("review", "done")


async def resolve(
    db: AsyncSession, *, user_id: uuid.UUID, conversation_id: uuid.UUID, settings_json: dict[str, Any]
) -> CourseTurn | None:
    """The course stage of an existing course conversation; None once its
    course was deleted (the conversation is an ordinary chat from then on)."""
    settings = CourseSettings.model_validate(settings_json)
    course_id = await course_builder.find_conversation_course(
        db, user_id=user_id, conversation_id=conversation_id
    )
    if course_id is None:
        return CourseTurn(settings=settings, stage="asking", course_id=None, build=None)
    try:
        build = await course_builder.get_build(db, user_id=user_id, course_id=course_id)
    except course_library.CourseLibraryError:
        return None
    stage: Stage = "confirmed" if build.status == "done" else "building"
    return CourseTurn(settings=settings, stage=stage, course_id=course_id, build=build)


def new_course_turn(settings: CourseSettings) -> CourseTurn:
    return CourseTurn(settings=settings, stage="asking", course_id=None, build=None)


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
    if turn.stage == "confirmed":
        return None
    return {"settings": course_builder.settings_text(turn.settings), "course_state": course_state(turn)}


def answered_questions(answer_tools: Sequence[dict[str, Any]]) -> list[AnsweredQuestion]:
    """Questionnaire answers (questionnaire_answer tool_json) as the builder
    reads them, in the order asked."""
    return [
        AnsweredQuestion(
            title=question["title"],
            answers=list(tool.get("answers", {}).get(question["id"], [])),
            slot=question.get("slot"),
        )
        for tool in answer_tools
        for question in tool.get("questions", [])
    ]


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
    """Every tool of a course conversation's turn, sharing one card slot."""
    ctx = TurnToolContext()
    linked = None if is_new else conversation_id
    if turn.stage == "confirmed":
        bindings = build_global_tools(user_id=user_id, conversation_id=linked, ctx=ctx)
    else:
        bindings = build_global_tools(
            user_id=user_id, conversation_id=linked, ctx=ctx, questionnaire_slots=course_builder.SLOTS
        )
        bindings.append(
            ToolBinding(
                spec=start_course_generation_spec(course_builder.SLOTS),
                handler=_start_handler(
                    ctx,
                    turn=turn,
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
    user_id: uuid.UUID,
    conversation_id: uuid.UUID,
    is_new: bool,
    user_tool: dict[str, Any] | None,
    launch: course_builder.Launch | None,
) -> ToolHandler:
    async def handler(call: ToolCall) -> AsyncIterator[ToolResult]:
        if ctx.card_emitted:
            yield ToolResult(response={"status": "rejected", "reason": render_template("tool_one_card")})
            return
        if is_new:
            # The conversation row is written when this turn ends.
            yield _rejected("course_start_first_turn")
            return
        try:
            written = _WRITTEN.validate_python(call.args.get("written", []))
        except ValidationError as exc:
            yield ToolResult(
                response={
                    "status": "invalid",
                    "errors": [{"loc": ".".join(map(str, e["loc"])), "msg": e["msg"]} for e in exc.errors()],
                }
            )
            return
        if launch is None:
            yield ToolResult(response={"status": "error", "instruction": render_template("course_start_error", {"code": "no_launch"})})
            return
        try:
            async with AsyncSessionLocal() as db:
                answers = await questionnaire_service.answers_in(db, conversation_id=conversation_id)
                if user_tool is not None:
                    answers.append(user_tool)
                original = await conversation_service.first_user_message(db, conversation_id=conversation_id)
                today = await local_today(db, user_id=user_id)
                result = await course_builder.hand_over(
                    db,
                    user_id=user_id,
                    request=HandOver(
                        conversation_id=conversation_id,
                        original_request=original or "",
                        settings=turn.settings,
                        written=written,
                        answered=answered_questions(answers),
                    ),
                    today=today,
                    launch=launch,
                )
        except course_builder.CourseBuilderError as error:
            if error.code == REQUIREMENTS_INCOMPLETE:
                missing = error.problems
                yield _rejected("course_start_rejected", {"missing": "、".join(missing)}, missing=missing)
            elif error.code == DEADLINE_NOT_AFTER_TODAY:
                yield _rejected("course_start_deadline")
            else:
                yield ToolResult(response={"status": "error", "instruction": render_template("course_start_error", {"code": error.code})})
            return
        except BusinessError as error:
            yield ToolResult(response={"status": "error", "instruction": render_template("course_start_error", {"code": error.code})})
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
            }
        )

    return handler
