"""Course builder (建课流程): the course chat hands over the requirements ->
knowledge map -> syllabus -> review and confirm. Confirming places the
course into the schedule in the same transaction: a course with a plan is
done only once it is placed.

The requirements are settled in a 课程生成模式 conversation
(services/course_conversation_service.py) on its slot table (槽位表,
slot_table.py: the six fixed slots, the extras; its rules live here, its
storage with the conversation). The hand-over reads that table and nothing
else, creates the course with its qa pairs and its schedule plan and starts
the first run, in one transaction.

A workflow over the course library and the course scheduler. Which step a
build is at is never stored: it is computed from what the course library
holds. Only what the library can't show is stored: whether an AI run is
going on and why the last one failed.

The two AI calls (the map, the syllabus) run in a Celery task (run); user
actions return at once and the page polls get_build. AI is called only
through ai_client, never inside a transaction scope, with pure checks. The
map is checked for structure only; nothing checks whether the order of its
edges makes sense.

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
    REQUIREMENTS_DOUBLED,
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
from services.course_builder.runner import AI_CALL_LIMIT_S, LEASE_S, give_up, run
from services.course_builder.settings import deadline_not_after_today
from services.course_builder.slot_table import SLOTS
from services.course_builder.slot_table import Changes as SlotChanges
from services.course_builder.slot_table import Table as SlotTable
from services.course_builder.slot_table import doubled as doubled_slots
from services.course_builder.slot_table import missing_slots as empty_slots
from services.course_builder.slot_table import qa_pairs as slot_qa_pairs
from services.course_builder.slot_table import table_text as slot_table_text
from services.course_builder.slot_table import write as write_slots
from services.course_builder.types import (
    BuildError,
    BuildStatus,
    BuildStep,
    BuildView,
    CourseSettings,
    HandOver,
    HandOverResult,
    PeriodChoice,
    Question,
    ScheduleChoice,
    ScheduleView,
    Volume,
)

__all__ = [
    "AI_CALL_LIMIT_S",
    "DEADLINE_NOT_AFTER_TODAY",
    "ENQUEUE_FAILED",
    "INTERNAL_ERROR",
    "LEASE_S",
    "NOT_STARTED",
    "REQUIREMENTS_DOUBLED",
    "REQUIREMENTS_INCOMPLETE",
    "SLOTS",
    "STALLED",
    "STEP_MISMATCH",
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
    "Question",
    "ScheduleChoice",
    "ScheduleView",
    "SlotChanges",
    "SlotTable",
    "Volume",
    "confirm",
    "deadline_not_after_today",
    "doubled_slots",
    "empty_slots",
    "find_conversation_course",
    "get_build",
    "get_schedule",
    "give_up",
    "hand_over",
    "retry",
    "run",
    "settings_text",
    "slot_qa_pairs",
    "slot_table_text",
    "write_slots",
]
