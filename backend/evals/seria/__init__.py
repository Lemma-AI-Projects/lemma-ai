"""Seria P4 Offline Evaluation Harness (pure zero-LLM / zero-DB package root)."""

from evals.seria.compare import compare_reports, render_comparison_markdown
from evals.seria.metrics import (
    METRIC_SPECS,
    aggregate_scenario_metrics,
    compute_ledger_metrics,
    evaluate_thresholds,
    render_markdown_report,
)
from evals.seria.replay import replay_revisions
from evals.seria.types import (
    ComparisonResult,
    EvalReport,
    EvidenceOutcomeSample,
    MetricSummary,
    PlannerAttemptTrace,
    PrecheckTrace,
    RatioStat,
    ReplayVerification,
    ScenarioResult,
    SpaceAuditSnapshot,
    ThresholdResult,
)

__all__ = [
    "METRIC_SPECS",
    "ComparisonResult",
    "EvalReport",
    "EvidenceOutcomeSample",
    "MetricSummary",
    "PlannerAttemptTrace",
    "PrecheckTrace",
    "RatioStat",
    "ReplayVerification",
    "ScenarioResult",
    "SpaceAuditSnapshot",
    "ThresholdResult",
    "aggregate_scenario_metrics",
    "compare_reports",
    "compute_ledger_metrics",
    "evaluate_thresholds",
    "render_comparison_markdown",
    "render_markdown_report",
    "replay_revisions",
]
