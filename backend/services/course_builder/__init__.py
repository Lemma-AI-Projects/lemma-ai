"""Course builder (建课流程): the course chat hands over the requirements ->
knowledge map -> map check -> syllabus -> review and confirm. Confirming
places the course into the schedule in the same transaction: a course with
a plan is done only once it is placed.

The requirements (the six fixed slots, the qa pairs) are settled in a
课程生成模式 conversation (services/course_conversation_service.py); the
hand-over creates the course with its qa pairs and its schedule plan and
starts the first run, in one transaction.

A workflow over the course library and the course scheduler. Which step a
build is at is never stored: it is computed from what the course library
holds and the builder's own intermediate data (course_builds.work_json).
Only what the library can't show is stored: whether an AI run is going on
and why the last one failed.

The four AI calls run in a Celery task (run); user actions return at once
and the page polls get_build. AI is called only through ai_client, never
inside a transaction scope, with pure checks.

Entries it calls:
- course library: create_course, write_qa_pairs, check_knowledge_map,
  check_syllabus_with_map, write_knowledge_map, write_syllabus,
  confirm_course; get_course, get_knowledge_map;
- course scheduler: save_plan, get_plan, place_into_schedule,
  placed_lessons.

This module is the only public entry.
"""

from services.course_builder.errors import (
    DEADLINE_NOT_AFTER_TODAY,
    ENQUEUE_FAILED,
    INTERNAL_ERROR,
    NOT_STARTED,
    REQUIREMENTS_INCOMPLETE,
    STALLED,
    STEP_MISMATCH,
    CourseBuilderError,
)
from services.course_builder.flow import (
    Launch,
    confirm,
    find_conversation_course,
    get_build,
    get_schedule,
    hand_over,
    retry,
    settings_text,
)
from services.course_builder.requirements import SLOTS, missing_slots, qa_pairs
from services.course_builder.runner import AI_CALL_LIMIT_S, LEASE_S, give_up, run
from services.course_builder.settings import deadline_not_after_today
from services.course_builder.types import (
    AnsweredQuestion,
    BuildError,
    BuildStatus,
    BuildStep,
    BuildView,
    CourseSettings,
    HandOver,
    HandOverResult,
    PeriodChoice,
    ScheduleChoice,
    ScheduleView,
    StatedPair,
    Volume,
)

__all__ = [
    "AI_CALL_LIMIT_S",
    "DEADLINE_NOT_AFTER_TODAY",
    "ENQUEUE_FAILED",
    "INTERNAL_ERROR",
    "LEASE_S",
    "NOT_STARTED",
    "REQUIREMENTS_INCOMPLETE",
    "SLOTS",
    "STALLED",
    "STEP_MISMATCH",
    "AnsweredQuestion",
    "BuildError",
    "BuildStatus",
    "BuildStep",
    "BuildView",
    "CourseBuilderError",
    "CourseSettings",
    "HandOver",
    "HandOverResult",
    "Launch",
    "PeriodChoice",
    "ScheduleChoice",
    "ScheduleView",
    "StatedPair",
    "Volume",
    "confirm",
    "deadline_not_after_today",
    "find_conversation_course",
    "get_build",
    "get_schedule",
    "give_up",
    "hand_over",
    "missing_slots",
    "qa_pairs",
    "retry",
    "run",
    "settings_text",
]
