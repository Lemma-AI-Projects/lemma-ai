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

The AI calls (the map, the syllabus, a revision after the user's words) run
in a Celery task (run); user actions return at once and the page polls
poll_build. AI is called only through ai_client, never inside a transaction
scope, with pure checks. The map is checked for structure only; nothing
checks whether the order of its edges makes sense.

A run of a build handed over from a conversation ends with its closing
turn: the course chat (passed in as `close`) says how the run went and
sends the decision questionnaire, written with the run's end. What the
user picks there is carried out by `decide`; what he writes himself may
become a revision request (`request_revision`). A run that ended without
its closing turn owes it: poll_build claims it for the closing-only task
(close_run), or a turn of the conversation that sent the questionnaire
itself closes it (close_by_turn).

Every start of the task is a run with a kind (build, retry, revise); the
build view lists them with how each ended (runs.py), and the conversation's
course cards each point at one by its id.

Entries it calls:
- course library: create_course, write_qa_pairs, check_knowledge_map,
  check_syllabus_with_map, write_knowledge_map, write_syllabus,
  confirm_course; get_course, get_knowledge_map;
- course scheduler: save_plan, get_plan, place_into_schedule,
  placed_lessons, preview_placement.

This module is the only public entry.
"""

from services.course_builder.errors import (
    DEADLINE_NOT_AFTER_TODAY,
    ENQUEUE_FAILED,
    INTERNAL_ERROR,
    NOT_STARTED,
    REQUIREMENTS_DOUBLED,
    REQUIREMENTS_INCOMPLETE,
    REVISIONS_USED_UP,
    STALLED,
    STEP_MISMATCH,
    CourseBuilderError,
)
from services.course_builder.flow import (
    Launch,
    LaunchClose,
    close_by_turn,
    decide,
    find_conversation_course,
    get_build,
    get_schedule,
    hand_over,
    poll_build,
    request_revision,
    schedule_text,
    settings_text,
)
from services.course_builder.ai_steps import Call as AICall
from services.course_builder.ai_steps import arrange_syllabus, draw_map
from services.course_builder.ai_steps import revise as revise_with_ai
from services.course_builder.review import (
    DECISIONS,
    Choice,
    Decision,
    DecisionKind,
    Revision,
    decision_args,
    diff_text,
    lesson_count,
    outline_text,
    read_decision,
    same_map,
    same_syllabus,
    version_diff,
)
from services.course_builder.runner import (
    AI_CALL_LIMIT_S,
    CLOSING_LEASE_S,
    LEASE_S,
    Close,
    WriteClosing,
    close_run,
    give_up,
    run,
)
from services.course_builder.settings import deadline_not_after_today
from services.product_params import COURSE_BUILDER as _PARAMS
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
    BuildRun,
    BuildStatus,
    BuildStep,
    BuildView,
    Closing,
    ClosingEvent,
    CourseSettings,
    HandOver,
    HandOverResult,
    PeriodChoice,
    Placement,
    Question,
    RevisionRecord,
    RevisionSource,
    RunKind,
    RunResult,
    RunRevision,
    ScheduleChoice,
    ScheduleView,
    VersionState,
    Volume,
)

MAX_REVISIONS = _PARAMS.max_revisions

__all__ = [
    "AI_CALL_LIMIT_S",
    "CLOSING_LEASE_S",
    "DECISIONS",
    "DEADLINE_NOT_AFTER_TODAY",
    "ENQUEUE_FAILED",
    "INTERNAL_ERROR",
    "LEASE_S",
    "MAX_REVISIONS",
    "NOT_STARTED",
    "REQUIREMENTS_DOUBLED",
    "REQUIREMENTS_INCOMPLETE",
    "REVISIONS_USED_UP",
    "SLOTS",
    "STALLED",
    "STEP_MISMATCH",
    "AICall",
    "BuildError",
    "BuildRun",
    "BuildStatus",
    "BuildStep",
    "BuildView",
    "Choice",
    "Close",
    "Closing",
    "ClosingEvent",
    "CourseBuilderError",
    "CourseSettings",
    "Decision",
    "DecisionKind",
    "HandOver",
    "HandOverResult",
    "Launch",
    "LaunchClose",
    "PeriodChoice",
    "Placement",
    "Question",
    "Revision",
    "RevisionRecord",
    "RevisionSource",
    "RunKind",
    "RunResult",
    "RunRevision",
    "ScheduleChoice",
    "ScheduleView",
    "SlotChanges",
    "SlotTable",
    "VersionState",
    "Volume",
    "WriteClosing",
    "arrange_syllabus",
    "close_by_turn",
    "close_run",
    "deadline_not_after_today",
    "decide",
    "decision_args",
    "diff_text",
    "doubled_slots",
    "draw_map",
    "empty_slots",
    "find_conversation_course",
    "get_build",
    "get_schedule",
    "give_up",
    "hand_over",
    "lesson_count",
    "outline_text",
    "poll_build",
    "read_decision",
    "request_revision",
    "revise_with_ai",
    "run",
    "same_map",
    "same_syllabus",
    "schedule_text",
    "settings_text",
    "slot_qa_pairs",
    "slot_table_text",
    "version_diff",
    "write_slots",
]
