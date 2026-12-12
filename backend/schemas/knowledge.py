"""API contracts for the knowledge layer.

Wire format is camelCase (same convention as `schemas/doc.py`).

One contract deserves to be read before anything else: `LearningBriefOut.to_wire`.
`frontend/src/features/learn-space/brief/types.ts` has carried the Learning Brief
shape since 2026-09-14 with **no numeric field anywhere** — this is the backend
half of that promise, and it is enforced by there being nothing numeric to send.

The brief is **fully derived**. No model call, no cached snapshot, no
`AIUseCase`: every section is a computable quantity of the knowledge structure
(see `ai/knowledge/state.py`). That is why the earlier plan's
`learning_brief_json` cache column and its AI use case are gone — a derived
value cannot drift and cannot be invented.
"""

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

ItemKind = Literal["concept", "skill", "problem_type"]
ItemStatus = Literal["active", "retired"]
EdgeConfidence = Literal["agent_drafted", "user_confirmed"]
Verdict = Literal["correct", "incorrect", "no_verdict"]
EvidenceTier = Literal["A", "B", "C"]
StateValue = Literal["mastered", "not_mastered", "unassessed"]
StateOrigin = Literal["observed", "inferred", "self_reported"]


class _Camel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class KnowledgeItemOut(_Camel):
    id: uuid.UUID
    project_id: uuid.UUID
    label: str
    kind: ItemKind
    origin: str
    status: ItemStatus
    source_ref: dict[str, Any] | None = None


class KnowledgeEdgeOut(_Camel):
    id: uuid.UUID
    from_item_id: uuid.UUID
    to_item_id: uuid.UUID
    confidence: EdgeConfidence
    counterexample_count: int


class ItemStateOut(_Camel):
    """One item's derived status. A **fact** plus its provenance — no score.

    `evidence_count` is the number of records behind the conclusion, which is
    what "每条结论能说出依据是几条记录" asks for. It is a count, not a metric:
    there is no denominator, so it cannot be read as a percentage.
    """

    item_id: uuid.UUID
    label: str
    value: StateValue
    origin: StateOrigin | None = None
    evidence_count: int = 0
    last_confirmed_at: datetime | None = None


class KnowledgeStructureOut(_Camel):
    """The audit surface: what the structure is and what was derived from it."""

    project_id: uuid.UUID
    items: list[KnowledgeItemOut]
    edges: list[KnowledgeEdgeOut]
    states: list[ItemStateOut]
    outer_fringe: list[uuid.UUID]
    inner_fringe: list[uuid.UUID]
    violations: list[tuple[uuid.UUID, uuid.UUID]]
    overridden_ids: list[uuid.UUID]
    ignored_evidence: int


class KnowledgeEvidenceIn(_Camel):
    """One piece of evidence. The only write path into Learner State.

    The four P1 fields at the bottom are *optional statements*, and absent is not
    the same as the default: `transfer=None` means "nobody said", while `False`
    means "this was a repeat of the same problem". A surface that does not know
    must leave it out rather than send `false`, or the record would claim a fact
    its author never established.
    """

    project_id: uuid.UUID
    # Either identify the item directly, or name it and let the service resolve
    # it inside the space (the agent talks in labels, not uuids).
    item_id: uuid.UUID | None = None
    item_label: str | None = None
    verdict: Verdict
    tier: EvidenceTier = "A"
    independent: bool = True
    hint_used: bool = False
    # Mandatory for tier B: an unreviewable rubric call is not evidence.
    reasoning: str | None = None
    response_ref: dict[str, Any] | None = None
    # --- P1 evidence dimensions (§05) -------------------------------------
    #: Which try at this item. Two rows with the same number are one attempt and
    #: are counted once; absent means the surface did not track attempts.
    attempt_no: int | None = Field(default=None, ge=1)
    #: Isomorphic new situation, rather than a repeat of the same problem.
    transfer: bool | None = None
    elapsed_ms: int | None = Field(default=None, ge=0)
    hint_level: int | None = Field(default=None, ge=0)


class KnowledgeEvidenceOut(_Camel):
    id: uuid.UUID
    project_id: uuid.UUID
    item_id: uuid.UUID | None = None
    item_label: str | None = None
    verdict: Verdict
    tier: EvidenceTier
    independent: bool
    hint_used: bool
    reasoning: str | None = None
    created_at: datetime
    #: Echoed back exactly as recorded, so a caller can see that "not stated"
    #: survived as "not stated" instead of being defaulted somewhere on the way.
    attempt_no: int | None = None
    transfer: bool | None = None
    elapsed_ms: int | None = None
    hint_level: int | None = None


class KnowledgeImportIn(_Camel):
    """The Phase-0 draft, as data. Produced by a human-reviewed LLM draft."""

    class DraftItem(_Camel):
        ref: str
        label: str
        kind: ItemKind = "concept"
        source: dict[str, Any] | None = None
        origin: str = "agent_drafted"

    class DraftEdge(_Camel):
        from_ref: str = Field(alias="from")
        to_ref: str = Field(alias="to")
        confidence: EdgeConfidence = "agent_drafted"
        why: str | None = None

    items: list[DraftItem]
    edges: list[DraftEdge] = Field(default_factory=list)


class KnowledgeImportOut(_Camel):
    project_id: uuid.UUID
    items_created: int
    items_reused: int
    edges_created: int
    edges_skipped: int


class LearningBriefNextStep(_Camel):
    """One step of "接下来". Always derivable, never invented.

    `reason` is a fact about the prerequisite order, not a score: it names why
    this item is reachable now, and how many records stand behind it.
    `href` is deliberately never filled in Phase 1 — steps open a conversation
    in the space (`prompt`) instead of depending on a course lesson link.
    """

    id: uuid.UUID
    title: str
    reason: str | None = None
    href: str | None = None
    prompt: str | None = None


class LearningBriefOut(_Camel):
    """The Learning Brief. Every field here is computed, none is generated.

    Mapping (see plan §3 B5): `alreadyHave` = the state, `developing` = the
    inner fringe ("just learned, not settled"), `nextSteps` = the outer fringe,
    `doing` = items with recent evidence. Three sections are omitted entirely
    when empty, on purpose: the panel's rule is "no evidence -> whole section
    hidden", so thin data must read as a *short* brief, not an invented one.
    """

    project_id: uuid.UUID
    space_name: str
    goal: str | None = None
    is_goal_inferred: bool = False
    doing: list[str] | None = None
    already_have: list[str] | None = None
    developing: list[str] | None = None
    main_obstacle: str | None = None
    next_steps: list[LearningBriefNextStep] = Field(default_factory=list)
    generated_at: datetime | None = None

    def to_wire(self) -> dict[str, Any]:
        """Exactly what `brief/types.ts` expects. Written out longhand rather
        than via `exclude_none` because the keys are not uniformly optional:

          * always present — `projectId`, `spaceName`, `goal`, `isGoalInferred`,
            `nextSteps`, `generatedAt` (`nextSteps` must be an array so the
            panel can map over it; `goal` must be present even when null);
          * present only when non-empty — `doing`, `alreadyHave`, `developing`,
            `mainObstacle`.
        """
        wire: dict[str, Any] = {
            "projectId": str(self.project_id),
            "spaceName": self.space_name,
            "goal": self.goal,
            "isGoalInferred": self.is_goal_inferred,
            "nextSteps": [
                {
                    "id": str(step.id),
                    "title": step.title,
                    **({"reason": step.reason} if step.reason else {}),
                    **({"href": step.href} if step.href else {}),
                    **({"prompt": step.prompt} if step.prompt else {}),
                }
                for step in self.next_steps
            ],
            "generatedAt": self.generated_at.isoformat() if self.generated_at else None,
        }
        for key, value in (
            ("doing", self.doing),
            ("alreadyHave", self.already_have),
            ("developing", self.developing),
            ("mainObstacle", self.main_obstacle),
        ):
            if value:
                wire[key] = value
        return wire


class ReviewItemOut(_Camel):
    """One re-check the queue is proposing — with every fact behind its position.

    `reasons` is shown verbatim by the inspector and contains only counts and
    dates. There is deliberately no probability field: §0.5 of the design forbids
    an uncalibrated number, and a `score` alone would be read as one, which is why
    it is a *rank* (unitless, only comparable within this queue) rather than a
    percentage.
    """

    id: uuid.UUID
    label: str
    last_confirmed_at: datetime | None = None
    interval_days: int
    due_at: datetime
    overdue_days: float
    dependents: int
    difficulty: float
    score: float
    evidence_count: int
    reasons: list[str] = Field(default_factory=list)


class UnschedulableOut(_Camel):
    """A mastered item the queue cannot date, and the reason.

    Returned rather than dropped so "we did not schedule this" is visible instead
    of looking like "it did not need reviewing".
    """

    id: uuid.UUID
    label: str
    reason: str


class ReviewQueueOut(_Camel):
    """Today's re-checks. A read: nothing here changes a state.

    `notMastered` and `unassessed` are counts, not lists: those items belong to
    "what to learn", which is the brief's job. Merging them here is how a review
    queue quietly becomes a second curriculum.
    """

    project_id: uuid.UUID
    generated_at: datetime
    items: list[ReviewItemOut] = Field(default_factory=list)
    unschedulable: list[UnschedulableOut] = Field(default_factory=list)
    not_mastered: int = 0
    unassessed: int = 0
    deferred: int = 0
    due_total: int = 0


class ItemEvidenceOut(_Camel):
    """One record behind an item's conclusion, with the facts around it.

    This is the row §06's state card is built from: verdict and how it was
    obtained (the two things that decide whether it counted), plus the P1
    dimensions when the surface recorded them. `counted` is derived — it says
    whether this row entered the fold — so the UI never has to re-implement
    `is_evidence_admissible` in TypeScript and get it subtly wrong.
    """

    id: uuid.UUID
    verdict: Verdict
    tier: EvidenceTier
    independent: bool
    hint_used: bool
    reasoning: str | None = None
    created_at: datetime
    counted: bool
    attempt_no: int | None = None
    transfer: bool | None = None
    elapsed_ms: int | None = None
    hint_level: int | None = None


class ItemNeighborOut(_Camel):
    """A prerequisite or a dependent, with its own derived value.

    Values are included because "why is this not mastered" is almost always a
    question about a neighbour: either a prerequisite is missing, or a dependent
    pulled it down.
    """

    id: uuid.UUID
    label: str
    value: StateValue


class ItemReviewOut(_Camel):
    """When this item is due again, or why it cannot be scheduled.

    Exactly the facts the queue orders by, for one item. `due_at` and `overdue_days`
    are null when the item is mastered without a confirmation (inferred) or is not
    mastered at all — in both cases `reason` says which.
    """

    schedulable: bool
    interval_days: int | None = None
    due_at: datetime | None = None
    overdue_days: float | None = None
    stale: bool = False
    reason: str | None = None


class ItemDetailOut(_Camel):
    """The read-only inspector for one item (§11).

    Read-only is the requirement, not an omission: §12 puts "inspector 只读" in P1,
    and the correction channel (`POST /state/correct`) is deliberately later —
    a user override that writes evidence needs its own evidence model, or "我有异议"
    becomes a way to move a state by asserting.
    """

    project_id: uuid.UUID
    item: KnowledgeItemOut
    value: StateValue
    origin: StateOrigin | None = None
    evidence_count: int = 0
    last_confirmed_at: datetime | None = None
    evidence: list[ItemEvidenceOut] = Field(default_factory=list)
    #: Records that named this item but never entered the fold, and why — the
    #: answer to "I answered it, why is it still unassessed".
    uncounted: list[ItemEvidenceOut] = Field(default_factory=list)
    prerequisites: list[ItemNeighborOut] = Field(default_factory=list)
    dependents: list[ItemNeighborOut] = Field(default_factory=list)
    #: Prerequisite edges this item contradicts, as `(prerequisite, dependent)`.
    violations: list[tuple[uuid.UUID, uuid.UUID]] = Field(default_factory=list)
    review: ItemReviewOut
    generated_at: datetime
