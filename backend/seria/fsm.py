"""Chunk 9-state finite state machine (FSM).

Terminal statuses (`completed`, `skipped`, `archived`) are immutable in content
and ordering; only `completed/skipped -> archived` is allowed (via milestone
archival). If a learner later forgets a mastered concept (`LAPSE`), the system
inserts a fresh review/contrastive chunk rather than rewriting history.
"""

from __future__ import annotations

from seria.types import ChunkStatus

TERMINAL_STATUSES: frozenset[ChunkStatus] = frozenset(
    {"completed", "skipped", "archived"}
)

SATISFIES_PREREQUISITE_STATUSES: frozenset[ChunkStatus] = frozenset(
    {"completed", "skipped", "archived"}
)

IN_FLIGHT_STATUSES: frozenset[ChunkStatus] = frozenset(
    {"active", "paused", "detoured"}
)

UPCOMING_STATUSES: frozenset[ChunkStatus] = frozenset(
    {"draft", "queued", "ready"}
)

ALLOWED_TRANSITIONS: dict[ChunkStatus, frozenset[ChunkStatus]] = {
    "draft": frozenset({"queued", "skipped", "archived"}),
    "queued": frozenset({"ready", "skipped"}),
    "ready": frozenset({"active", "queued", "skipped"}),
    "active": frozenset({"paused", "detoured", "completed", "skipped"}),
    "paused": frozenset({"active", "skipped"}),
    "detoured": frozenset({"active", "paused", "skipped"}),
    "completed": frozenset({"archived"}),
    "skipped": frozenset({"archived"}),
    "archived": frozenset(),
}


def can_transition(from_status: ChunkStatus, to_status: ChunkStatus) -> bool:
    """Return True iff `from_status -> to_status` is explicitly legal."""
    return to_status in ALLOWED_TRANSITIONS[from_status]


def is_terminal(status: ChunkStatus) -> bool:
    """Return True for immutable historical end states."""
    return status in TERMINAL_STATUSES


def satisfies_prerequisite(status: ChunkStatus) -> bool:
    """Return True when an upstream chunk unlocks downstream dependents."""
    return status in SATISFIES_PREREQUISITE_STATUSES
