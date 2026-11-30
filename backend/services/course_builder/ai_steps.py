"""The six AI calls of the course builder.

No database in here (the dependency test keeps it that way): everything a
call needs is read beforehand and passed in, and every check handed to
generate() is a pure function over the model's output. The prompts are the
templates in ai/prompts/templates/; this module only fills in the data.

Each call either returns what the next write needs, or raises AIStepFailed.
"""

import json
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from ai import AIError, AIOutputRejectedError, AIUseCase, ChatMessage, ai_client, render_user_prompt
from services.course_builder import cross_check, map_checks, questionnaire, syllabus_checks, texts
from services.course_builder.errors import AIStepFailed
from services.course_builder.types import (
    DrawOutput,
    FollowupOutput,
    IntakeOutput,
    RedrawOutput,
    RulingOutput,
    SyllabusOutput,
)
from services.course_library import EdgeInput, KnowledgeMapInput, QAPair, SyllabusInput

logger = logging.getLogger("lemma.course_builder.ai_steps")


@dataclass(frozen=True)
class Call:
    """Who the call is for, and how many redos a failed check gets."""

    course_id: uuid.UUID
    user_id: uuid.UUID
    retries: int


async def _generate[T](
    call: Call,
    use_case: AIUseCase,
    prompt: str,
    output_type: type[T],
    check: Callable[[T], list[str]],
    *,
    prompt_vars: dict[str, str] | None = None,
    history: list[ChatMessage] | None = None,
) -> T:
    def logged_check(output: T) -> list[str]:
        problems = check(output)
        if problems:
            logger.info(
                "course %s: %s output failed the check: %s",
                call.course_id,
                use_case.value,
                json.dumps(problems, ensure_ascii=False),
            )
        return problems

    try:
        return await ai_client.generate(
            use_case,
            prompt,
            output_type,
            user_id=str(call.user_id),
            prompt_vars=prompt_vars,
            history=history,
            check=logged_check,
            retries=call.retries,
            course_id=str(call.course_id),
        )
    except AIOutputRejectedError as error:
        raise AIStepFailed(error.code, error.problems) from error
    except AIError as error:
        raise AIStepFailed(error.code) from error


def _map(points: list[str], edges: list[Any]) -> KnowledgeMapInput:
    return KnowledgeMapInput(
        points=list(points), edges=[EdgeInput(before=e.before, after=e.after) for e in edges]
    )


# ---------- 问卷 ----------


async def intake(call: Call, *, original: str, settings_text: str) -> IntakeOutput:
    """① 读原话: written pairs and round 1 questions. Check one."""
    prompt = render_user_prompt(
        AIUseCase.COURSE_INTAKE,
        {"original": json.dumps(original, ensure_ascii=False), "settings": settings_text},
    )
    return await _generate(
        call, AIUseCase.COURSE_INTAKE, prompt, IntakeOutput, questionnaire.intake_problems
    )


async def followup(
    call: Call,
    *,
    original: str,
    pairs: list[QAPair],
    settings_text: str,
    count_range: tuple[int, int],
) -> FollowupOutput:
    """③ 写第二轮: reads the original words and every pair so far. Check two."""
    prompt = render_user_prompt(
        AIUseCase.COURSE_FOLLOWUP,
        {"need": texts.need_text(original, pairs), "settings": settings_text},
    )
    return await _generate(
        call,
        AIUseCase.COURSE_FOLLOWUP,
        prompt,
        FollowupOutput,
        lambda output: questionnaire.followup_problems(output, count_range),
        prompt_vars={"round2_min": str(count_range[0]), "round2_max": str(count_range[1])},
    )


# ---------- 知识地图 ----------


def draw_prompt(need: str, volume_line: str) -> str:
    """The drawing prompt; rebuilt from the same data when the gaps are
    handed back to the AI that drew 图一."""
    return render_user_prompt(AIUseCase.COURSE_MAP_DRAW, {"need": need, "volume_line": volume_line})


async def draw_map(
    call: Call, *, need: str, volume_line: str, point_range: tuple[int, int]
) -> KnowledgeMapInput:
    """画图一, checked by the structure check; what passes is 图一."""
    output = await _generate(
        call,
        AIUseCase.COURSE_MAP_DRAW,
        draw_prompt(need, volume_line),
        DrawOutput,
        lambda o: map_checks.map_problems(_map(o.points, o.edges), point_range),
    )
    return _map(output.points, output.edges)


async def redraw_edges(
    call: Call, *, need: str, points: list[str], point_range: tuple[int, int]
) -> KnowledgeMapInput:
    """重画连线 (图二): only the requirements and the point list, never 图一's
    edges or the volume. Same structure check."""
    prompt = render_user_prompt(
        AIUseCase.COURSE_MAP_REDRAW, {"need": need, "names": texts.names_text(points)}
    )
    output = await _generate(
        call,
        AIUseCase.COURSE_MAP_REDRAW,
        prompt,
        RedrawOutput,
        lambda o: map_checks.map_problems(_map(points, o.edges), point_range),
    )
    return _map(points, output.edges)


async def rule_gaps(
    call: Call,
    *,
    need: str,
    volume_line: str,
    point_range: tuple[int, int],
    map_one: KnowledgeMapInput,
    gaps: list[cross_check.Gap],
) -> KnowledgeMapInput:
    """定夺: the conversation is rebuilt — the drawing prompt, then 图一 as the
    model's own answer — and the gaps follow. Every gap answered exactly
    once, and the settled map passes the structure check."""
    one = cross_check.edges_of(map_one)

    def settled(output: RulingOutput) -> KnowledgeMapInput:
        rulings = cross_check.rulings_from(gaps, output.answers)
        return cross_check.with_edges(map_one, cross_check.settle(one, gaps, rulings))

    def check(output: RulingOutput) -> list[str]:
        problems = cross_check.ruling_problems(len(gaps), output.answers)
        if problems:
            return problems
        return map_checks.map_problems(settled(output), point_range)

    prompt = render_user_prompt(
        AIUseCase.COURSE_MAP_RULING,
        {"gap_count": str(len(gaps)), "gaps": texts.gaps_text(gaps)},
    )
    history = [
        ChatMessage(role="user", content=draw_prompt(need, volume_line)),
        ChatMessage(role="assistant", content=texts.map_answer_json(map_one)),
    ]
    output = await _generate(
        call, AIUseCase.COURSE_MAP_RULING, prompt, RulingOutput, check, history=history
    )
    return settled(output)


# ---------- 排课 ----------


async def arrange_syllabus(
    call: Call,
    *,
    need: str,
    volume_line: str,
    knowledge_map: KnowledgeMapInput,
    max_lessons: int,
) -> SyllabusInput:
    """排课, checked against the map read before the call."""
    prompt = render_user_prompt(
        AIUseCase.COURSE_SYLLABUS,
        {"need": need, "volume_line": volume_line, "map": texts.map_text(knowledge_map)},
    )
    output = await _generate(
        call,
        AIUseCase.COURSE_SYLLABUS,
        prompt,
        SyllabusOutput,
        lambda o: syllabus_checks.syllabus_problems(
            syllabus_checks.to_syllabus_input(o), knowledge_map, max_lessons
        ),
        prompt_vars={"max_lessons": str(max_lessons)},
    )
    return syllabus_checks.to_syllabus_input(output)
