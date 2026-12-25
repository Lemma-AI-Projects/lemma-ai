"""Structured domain errors for the deterministic Seria kernel.

Every failure carries a machine-readable `code`, an HTTP-aligned `status_code`,
and (for validation failures) a structured list of rule violations so callers —
whether REST clients or an LLM planner's single retry — know *exactly* what
broke without parsing prose.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ValidationViolation:
    """One deterministic invariant breach caught by `seria.validator`."""

    rule: str
    message: str
    chunk_id: str | None = None
    track_id: str | None = None
    escalates_to_l2: bool = False

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "rule": self.rule,
            "message": self.message,
            "escalates_to_l2": self.escalates_to_l2,
        }
        if self.chunk_id is not None:
            out["chunk_id"] = self.chunk_id
        if self.track_id is not None:
            out["track_id"] = self.track_id
        return out


class SeriaError(Exception):
    """Base error for all deterministic Seria kernel & store refusals."""

    code: str = "seria_error"
    status_code: int = 400

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
        violations: list[ValidationViolation] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        self.violations: list[ValidationViolation] = violations or []

    def to_detail(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.violations:
            payload["violations"] = [v.to_dict() for v in self.violations]
        return payload


class StaleRevisionError(SeriaError):
    """Optimistic lock conflict: caller's `expected_revision` is behind DB."""

    code = "stale_revision"
    status_code = 409

    def __init__(self, expected: int, actual: int) -> None:
        super().__init__(
            f"expected revision {expected}, but current revision is {actual}",
            violations=[
                ValidationViolation(
                    rule="V01_STALE_REVISION",
                    message=f"expected revision {expected}, actual revision {actual}",
                )
            ],
        )
        self.expected = expected
        self.actual = actual


class SeriaValidationError(SeriaError):
    """Zero-Trust validator refused a patch batch; nothing was mutated."""

    code = "seria_validation_failed"
    status_code = 422

    def __init__(
        self,
        violations: list[ValidationViolation],
        message: str | None = None,
    ) -> None:
        summary = message or "; ".join(
            f"[{v.rule}] {v.message}" for v in violations
        )
        super().__init__(summary, violations=violations)


class ChunkNotFoundError(SeriaError):
    code = "chunk_not_found"
    status_code = 404


class TrackNotFoundError(SeriaError):
    code = "track_not_found"
    status_code = 404


class ProposalNotFoundError(SeriaError):
    code = "proposal_not_found"
    status_code = 404


class ProposalStateError(SeriaError):
    code = "proposal_invalid_state"
    status_code = 422


class RevisionNotFoundError(SeriaError):
    code = "revision_not_found"
    status_code = 404


class UndoNotAllowedError(SeriaError):
    code = "undo_not_allowed"
    status_code = 422
