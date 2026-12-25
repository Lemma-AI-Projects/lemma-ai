"""Structured schemas for the Seria P4 Offline Evaluation Harness.

Strictly zero-LLM and zero-DB dependencies so snapshot audits, metric
computations, and A/B report comparisons run offline anywhere.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from seria.precheck import PrecheckDecisionKind
from seria.types import ProposalRecord, RevisionRecord, SeriaChunk

EvalMode = Literal["deterministic", "live", "audit"]
ThresholdStatus = Literal["pass", "fail", "no_sample"]
CompareDirection = Literal["higher_is_better", "lower_is_better"]
CompareVerdict = Literal["improved", "unchanged", "regressed", "no_sample"]


class RatioStat(BaseModel):
    """Honest ratio: returns `rate=None` when denominator is 0 (never fakes 0% or 100%)."""

    numerator: int = 0
    denominator: int = 0

    @property
    def rate(self) -> float | None:
        if self.denominator <= 0:
            return None
        return round(self.numerator / self.denominator, 4)

    def format_pct(self) -> str:
        r = self.rate
        if r is None:
            return "N/A (0/0)"
        return f"{r * 100:.1f}% ({self.numerator}/{self.denominator})"


class PlannerAttemptTrace(BaseModel):
    """One invocation of a Seria LLM planner (or deterministic stub in bench mode)."""

    scenario: str
    use_case: Literal["seria_init", "seria_expand", "seria_detour", "seria_replan"]
    attempt_count: int = Field(ge=1)
    first_pass_valid: bool
    final_valid: bool
    violated_rules: list[str] = Field(default_factory=list)
    latency_ms: float | None = None


class PrecheckTrace(BaseModel):
    """One invocation of the offline `precheck.evaluate_offline_replan` gate."""

    scenario: str
    step_label: str
    decision: PrecheckDecisionKind
    reason: str
    llm_called: bool


class EvidenceOutcomeSample(BaseModel):
    """Lightweight read-only projection of a `knowledge_evidence` row for M3."""

    item_id: str
    item_label: str = ""
    verdict: Literal["correct", "incorrect", "no_verdict"]
    independent: bool = True
    created_at: datetime


class SpaceAuditSnapshot(BaseModel):
    """Portable, byte-reproducible snapshot of one Space's Seria + evidence history."""

    space_id: uuid.UUID
    user_id: uuid.UUID
    space_name: str = ""
    captured_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    current_revision: int = 0
    revisions: list[RevisionRecord] = Field(default_factory=list)
    proposals: list[ProposalRecord] = Field(default_factory=list)
    chunks: list[SeriaChunk] = Field(default_factory=list)
    evidence_outcomes: list[EvidenceOutcomeSample] = Field(default_factory=list)


class ReplayVerification(BaseModel):
    """Integrity verification result from replaying `seria_revisions` from rev 0."""

    replayed_count: int = 0
    final_revision: int = 0
    contiguous: bool = True
    terminal_mutations: int = 0
    errors: list[str] = Field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.contiguous and self.terminal_mutations == 0 and len(self.errors) == 0


class MetricSummary(BaseModel):
    """All 6 Seria core orchestration quality & cost metrics (M1-M6)."""

    first_pass_validation: RatioStat = Field(default_factory=RatioStat)  # M1
    plan_churn: RatioStat = Field(default_factory=RatioStat)  # M2
    detour_resolution: RatioStat = Field(default_factory=RatioStat)  # M3
    proposal_acceptance: RatioStat = Field(default_factory=RatioStat)  # M4a
    l3_undo: RatioStat = Field(default_factory=RatioStat)  # M4b
    offline_noop_savings: RatioStat = Field(default_factory=RatioStat)  # M5
    checkpoint_resume: RatioStat = Field(default_factory=RatioStat)  # M6

    rule_violation_counts: dict[str, int] = Field(default_factory=dict)
    planner_calls_by_use_case: dict[str, int] = Field(default_factory=dict)
    pending_proposals_count: int = 0
    total_revisions: int = 0


class ThresholdResult(BaseModel):
    metric: str
    label: str
    direction: CompareDirection
    threshold: float
    value: float | None
    formatted: str
    status: ThresholdStatus


class ScenarioResult(BaseModel):
    name: str
    description: str
    passed: bool
    assertions: list[str] = Field(default_factory=list)
    failures: list[str] = Field(default_factory=list)
    replay_ok: bool = True
    metrics: MetricSummary = Field(default_factory=MetricSummary)


class EvalReport(BaseModel):
    label: str
    mode: EvalMode
    generated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    config_snapshot: dict[str, Any] = Field(default_factory=dict)
    metrics: MetricSummary = Field(default_factory=MetricSummary)
    thresholds: list[ThresholdResult] = Field(default_factory=list)
    scenarios: list[ScenarioResult] = Field(default_factory=list)
    replay: ReplayVerification | None = None

    @property
    def all_passed(self) -> bool:
        scenarios_ok = all(s.passed for s in self.scenarios)
        thresholds_ok = all(t.status != "fail" for t in self.thresholds)
        replay_ok = self.replay.ok if self.replay is not None else True
        return scenarios_ok and thresholds_ok and replay_ok


class MetricComparisonRow(BaseModel):
    metric: str
    label: str
    direction: CompareDirection
    baseline: float | None
    candidate: float | None
    delta: float | None
    verdict: CompareVerdict


class ComparisonResult(BaseModel):
    baseline_label: str
    candidate_label: str
    tolerance: float
    rows: list[MetricComparisonRow] = Field(default_factory=list)
    regressions: list[str] = Field(default_factory=list)
    threshold_failures: list[str] = Field(default_factory=list)

    @property
    def passed(self) -> bool:
        return len(self.regressions) == 0 and len(self.threshold_failures) == 0
