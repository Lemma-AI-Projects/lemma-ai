"""Which action a course's state refuses, and with which code. Pure.

The actions lock the course row, build a CourseState from fresh values and
ask here before writing anything (invariant 7 and the handoff doc's rules
for confirmed and deleted courses).
"""

from dataclasses import dataclass
from typing import Literal

from services.course_library.errors import (
    COURSE_CONFIRMED,
    COURSE_DELETED,
    KNOWLEDGE_MAP_MISSING,
    SYLLABUS_MISSING,
)

Action = Literal[
    "write_qa_pairs",
    "write_knowledge_map",
    "write_syllabus",
    "confirm",
    "delete",
    "check_syllabus",
]


@dataclass(frozen=True)
class CourseState:
    confirmed: bool
    deleted: bool
    has_map: bool
    has_syllabus: bool


@dataclass(frozen=True)
class Verdict:
    """refuse: the error code to raise, or None. noop: nothing to do (the
    action was already done; repeating it changes nothing)."""

    refuse: str | None = None
    noop: bool = False


PROCEED = Verdict()
NOOP = Verdict(noop=True)


def verdict(action: Action, state: CourseState) -> Verdict:
    if action == "delete":
        return NOOP if state.deleted else PROCEED
    if action == "check_syllabus":
        return PROCEED if state.has_map else Verdict(refuse=KNOWLEDGE_MAP_MISSING)
    if state.deleted:
        return Verdict(refuse=COURSE_DELETED)
    if action == "confirm":
        if state.confirmed:
            return NOOP
        return PROCEED if state.has_syllabus else Verdict(refuse=SYLLABUS_MISSING)
    if state.confirmed:
        return Verdict(refuse=COURSE_CONFIRMED)
    if action == "write_syllabus" and not state.has_map:
        return Verdict(refuse=KNOWLEDGE_MAP_MISSING)
    return PROCEED
