"""The AI calls of the course builder: drawing the knowledge map, arranging
the syllabus, and revising both after the user's words (the requirements
are settled in the course chat before a build exists).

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

from ai import AIError, AIOutputRejectedError, AIUseCase, ai_client, render_user_prompt
from services.course_builder import map_checks, review, syllabus_checks, texts
from services.course_builder.errors import AIStepFailed
from services.course_builder.types import DrawOutput, ReviseOutput, SyllabusOutput
from services.course_library import EdgeInput, KnowledgeMapInput, SyllabusInput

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


# ---------- 知识地图 ----------


async def draw_map(
    call: Call, *, need: str, volume_line: str, point_range: tuple[int, int]
) -> KnowledgeMapInput:
    """画知识地图, checked by the structure check; what passes is the map."""
    output = await _generate(
        call,
        AIUseCase.COURSE_MAP_DRAW,
        render_user_prompt(AIUseCase.COURSE_MAP_DRAW, {"need": need, "volume_line": volume_line}),
        DrawOutput,
        lambda o: map_checks.map_problems(_map(o.points, o.edges), point_range),
    )
    return _map(output.points, output.edges)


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


# ---------- 按意见修改 ----------


async def revise(
    call: Call,
    *,
    need: str,
    volume_line: str,
    point_range: tuple[int, int],
    max_lessons: int,
    knowledge_map: KnowledgeMapInput,
    syllabus: SyllabusInput,
    request: str,
) -> review.Revision:
    """按意见修改: the current version and the user's words verbatim go in;
    a revised version (or the current one, with why nothing could be done)
    comes out, checked by review.revision_problems."""
    prompt = render_user_prompt(
        AIUseCase.COURSE_REVISE,
        {
            "need": need,
            "volume_line": volume_line,
            "map": texts.map_text(knowledge_map),
            "syllabus": texts.syllabus_text(syllabus),
            "request": request,
        },
    )
    output = await _generate(
        call,
        AIUseCase.COURSE_REVISE,
        prompt,
        ReviseOutput,
        lambda o: review.revision_problems(o, knowledge_map, syllabus, point_range, max_lessons),
        prompt_vars={"max_lessons": str(max_lessons)},
    )
    return review.revision_of(output, knowledge_map, syllabus)
