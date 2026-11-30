"""Syllabus check: the course library's 检查课表 (its pure entry, against
the map read before the AI call), then lessons per unit. Pure."""

from services.course_builder.types import SyllabusOutput
from services.course_library import (
    ChapterInput,
    KnowledgeMapInput,
    LessonInput,
    SyllabusInput,
    UnitInput,
    check_syllabus_with_map,
)


def to_syllabus_input(output: SyllabusOutput) -> SyllabusInput:
    return SyllabusInput(
        name=output.name,
        chapters=[
            ChapterInput(
                name=chapter.name,
                units=[
                    UnitInput(
                        name=unit.name,
                        lessons=[
                            LessonInput(
                                title=lesson.title, goal=lesson.goal, points=list(lesson.points)
                            )
                            for lesson in unit.lessons
                        ],
                    )
                    for unit in chapter.units
                ],
            )
            for chapter in output.chapters
        ],
    )


def unit_size_problems(syllabus: SyllabusInput, max_lessons: int) -> list[str]:
    return [
        f"单元「{unit.name}」有 {len(unit.lessons)} 节课，超过了 {max_lessons} 节"
        for chapter in syllabus.chapters
        for unit in chapter.units
        if len(unit.lessons) > max_lessons
    ]


def syllabus_problems(
    syllabus: SyllabusInput, knowledge_map: KnowledgeMapInput, max_lessons: int
) -> list[str]:
    """Course library's findings first, then lessons per unit."""
    return [
        *check_syllabus_with_map(syllabus, knowledge_map),
        *unit_size_problems(syllabus, max_lessons),
    ]
