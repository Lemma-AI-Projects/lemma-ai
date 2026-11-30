"""Course builder (建课流程): one sentence + course settings -> questionnaire
-> knowledge map -> map check -> syllabus -> review and confirm.

A workflow over the course library and the course scheduler. Which step a
build is at is never stored: it is computed from what the course library
holds and the builder's own intermediate data (course_builds.work_json).
Only what the library can't show is stored: whether an AI run is going on
and why the last one failed.

The six AI calls run in a Celery task (run); user actions return at once
and the page polls get_build. AI is called only through ai_client, never
inside a transaction scope, with pure checks.

Entries it calls:
- course library: create_course, write_qa_pairs, check_knowledge_map,
  check_syllabus_with_map, write_knowledge_map, write_syllabus,
  confirm_course; get_course, get_knowledge_map;
- course scheduler: save_plan, get_plan, preview, place_into_schedule.

This module is the only public entry.
"""

from services.course_builder.errors import (
    DEADLINE_NOT_AFTER_TODAY,
    ENQUEUE_FAILED,
    INTERNAL_ERROR,
    NOT_STARTED,
    QUESTIONNAIRE_INCOMPLETE,
    ROUND_ALREADY_SUBMITTED,
    STALLED,
    STEP_MISMATCH,
    UNKNOWN_QUESTION,
    CourseBuilderError,
)
from services.course_builder.flow import (
    Launch,
    confirm,
    get_build,
    place_into_schedule,
    retry,
    save_answers,
    schedule_preview,
    start_course,
)
from services.course_builder.runner import AI_CALL_LIMIT_S, LEASE_S, give_up, run
from services.course_builder.types import (
    AnswerInput,
    BuildError,
    BuildStatus,
    BuildStep,
    BuildView,
    PeriodChoice,
    QuestionnaireView,
    QuestionView,
    ScheduleChoice,
    ScheduleStatus,
    StartCourse,
    Volume,
)

__all__ = [
    "AI_CALL_LIMIT_S",
    "DEADLINE_NOT_AFTER_TODAY",
    "ENQUEUE_FAILED",
    "INTERNAL_ERROR",
    "LEASE_S",
    "NOT_STARTED",
    "QUESTIONNAIRE_INCOMPLETE",
    "ROUND_ALREADY_SUBMITTED",
    "STALLED",
    "STEP_MISMATCH",
    "UNKNOWN_QUESTION",
    "AnswerInput",
    "BuildError",
    "BuildStatus",
    "BuildStep",
    "BuildView",
    "CourseBuilderError",
    "Launch",
    "PeriodChoice",
    "QuestionView",
    "QuestionnaireView",
    "ScheduleChoice",
    "ScheduleStatus",
    "StartCourse",
    "Volume",
    "confirm",
    "get_build",
    "give_up",
    "place_into_schedule",
    "retry",
    "run",
    "save_answers",
    "schedule_preview",
    "start_course",
]
