"""Baseline vs. Candidate A/B comparator for Seria P4 Eval Reports.

Pure deterministic, zero-LLM, zero-DB. Evaluates metric deltas respecting
directionality (`higher_is_better` vs `lower_is_better`) and flags any
regression exceeding `tolerance` or any threshold failure on the candidate.
"""

from __future__ import annotations

from evals.seria.metrics import METRIC_SPECS
from evals.seria.types import (
    ComparisonResult,
    EvalReport,
    MetricComparisonRow,
    RatioStat,
)


def compare_reports(
    baseline: EvalReport,
    candidate: EvalReport,
    *,
    tolerance: float = 0.02,
) -> ComparisonResult:
    """Compare two `EvalReport` snapshots and classify each metric delta."""
    rows: list[MetricComparisonRow] = []
    regressions: list[str] = []

    for field_name, label, direction, _ in METRIC_SPECS:
        b_stat: RatioStat = getattr(baseline.metrics, field_name)
        c_stat: RatioStat = getattr(candidate.metrics, field_name)
        b_val = b_stat.rate
        c_val = c_stat.rate

        if b_val is None or c_val is None:
            rows.append(
                MetricComparisonRow(
                    metric=field_name,
                    label=label,
                    direction=direction,
                    baseline=b_val,
                    candidate=c_val,
                    delta=None,
                    verdict="no_sample",
                )
            )
            continue

        delta = round(c_val - b_val, 4)
        if direction == "higher_is_better":
            if delta < -tolerance:
                verdict = "regressed"
                regressions.append(
                    f"{label}: {b_val * 100:.1f}% -> {c_val * 100:.1f}% ({delta * 100:+.1f}pp)"
                )
            elif delta > tolerance:
                verdict = "improved"
            else:
                verdict = "unchanged"
        else:
            if delta > tolerance:
                verdict = "regressed"
                regressions.append(
                    f"{label}: {b_val * 100:.1f}% -> {c_val * 100:.1f}% ({delta * 100:+.1f}pp)"
                )
            elif delta < -tolerance:
                verdict = "improved"
            else:
                verdict = "unchanged"

        rows.append(
            MetricComparisonRow(
                metric=field_name,
                label=label,
                direction=direction,
                baseline=b_val,
                candidate=c_val,
                delta=delta,
                verdict=verdict,
            )
        )

    threshold_failures = [
        f"{t.label}: {t.formatted} (threshold {t.threshold * 100:.0f}%)"
        for t in candidate.thresholds
        if t.status == "fail"
    ]

    return ComparisonResult(
        baseline_label=baseline.label,
        candidate_label=candidate.label,
        tolerance=tolerance,
        rows=rows,
        regressions=regressions,
        threshold_failures=threshold_failures,
    )


def render_comparison_markdown(comp: ComparisonResult) -> str:
    """Render a concise Markdown A/B comparison table."""
    lines = [
        f"# Seria Eval Comparison: `{comp.baseline_label}` -> `{comp.candidate_label}`",
        f"- Gate: {'PASS' if comp.passed else 'FAIL'} (tolerance: {comp.tolerance * 100:.1f}pp)",
        "",
        "| Metric | Baseline | Candidate | Delta | Verdict |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in comp.rows:
        b_s = "N/A" if r.baseline is None else f"{r.baseline * 100:.1f}%"
        c_s = "N/A" if r.candidate is None else f"{r.candidate * 100:.1f}%"
        d_s = "—" if r.delta is None else f"{r.delta * 100:+.1f}pp"
        lines.append(
            f"| {r.label} | {b_s} | {c_s} | {d_s} | {r.verdict.upper()} |"
        )

    if comp.regressions:
        lines.extend(["", "## Regressions"])
        for msg in comp.regressions:
            lines.append(f"- {msg}")
    if comp.threshold_failures:
        lines.extend(["", "## Candidate Threshold Failures"])
        for msg in comp.threshold_failures:
            lines.append(f"- {msg}")

    return "\n".join(lines) + "\n"
