"""Pure deterministic M1-M6 metrics calculator and Markdown report renderer.

Strictly zero-LLM and zero-DB dependencies. Operates identically over real
PostgreSQL audit snapshots and simulated Golden benchmark scenarios.
"""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from typing import Any

from evals.seria.types import (
    CompareDirection,
    EvalReport,
    EvidenceOutcomeSample,
    MetricSummary,
    PlannerAttemptTrace,
    PrecheckTrace,
    RatioStat,
    ScenarioResult,
    ThresholdResult,
)
from seria.types import ProposalRecord, RevisionRecord, SeriaChunk

# (metric_field, human_label, direction, default_threshold)
METRIC_SPECS: tuple[tuple[str, str, CompareDirection, float], ...] = (
    ("first_pass_validation", "M1 校验一次通过率", "higher_is_better", 0.95),
    ("plan_churn", "M2 非用户计划抖动率", "lower_is_better", 0.15),
    ("detour_resolution", "M3 Detour 补救解决率", "higher_is_better", 0.75),
    ("proposal_acceptance", "M4a L2 提案采纳率", "higher_is_better", 0.60),
    ("l3_undo", "M4b L3 自动变更撤销率", "lower_is_better", 0.15),
    ("offline_noop_savings", "M5 离线 NO_OP 省钱率", "higher_is_better", 0.70),
    ("checkpoint_resume", "M6 断点续学成功率", "higher_is_better", 0.70),
)


def _iter_created_chunks(patch: dict[str, Any]) -> list[dict[str, Any]]:
    op = patch.get("op")
    if op in ("append_chunks", "insert_after"):
        return list(patch.get("chunks") or [])
    if op == "push_detour":
        return list(patch.get("detour_chunks") or [])
    return []


def compute_ledger_metrics(
    *,
    revisions: list[RevisionRecord],
    proposals: list[ProposalRecord],
    chunks: list[SeriaChunk] | None = None,
    evidence_outcomes: list[EvidenceOutcomeSample] | None = None,
    planner_traces: list[PlannerAttemptTrace] | None = None,
    precheck_traces: list[PrecheckTrace] | None = None,
) -> MetricSummary:
    """Compute M1-M6 from revision ledger, proposals, final chunks & traces."""
    ordered_revs = sorted(revisions, key=lambda r: r.revision)
    chunk_by_id: dict[str, SeriaChunk] = {c.id: c for c in (chunks or [])}

    # --- M1: Planner first-pass validation rate + V01-V12 histogram ----------
    p_traces = list(planner_traces or [])
    m1_num = sum(1 for t in p_traces if t.first_pass_valid)
    m1_den = len(p_traces)
    rule_counts: Counter[str] = Counter()
    use_case_counts: Counter[str] = Counter()
    for t in p_traces:
        use_case_counts[t.use_case] += 1
        for rule in t.violated_rules:
            rule_counts[rule] += 1

    # --- Track chunk lifecycles across revisions for M2, M3, M4b, M6 ---------
    near_leaf_ids: set[str] = set()
    for c in chunk_by_id.values():
        if not c.is_composite and c.horizon_tier == "near":
            near_leaf_ids.add(c.id)

    detour_target_by_id: dict[str, str] = {}
    detour_kp_refs_by_id: dict[str, set[str]] = {}
    for c in chunk_by_id.values():
        if c.detour_of is not None:
            detour_target_by_id[c.id] = c.detour_of
            detour_kp_refs_by_id[c.id] = set(c.kp_refs)

    detour_completed_at: dict[str, datetime] = {}
    target_completed_after: dict[str, datetime] = {}

    paused_with_checkpoint: set[str] = set()
    resumed_after_checkpoint: set[str] = set()
    completed_after_resume: set[str] = set()

    churned_near_events = 0
    l3_total = 0
    l3_undone = 0

    for rev in ordered_revs:
        # M4b: L3 runtime actions (exclude bootstrap `init`)
        if rev.autonomy_level == "L3" and rev.trigger_kind != "init":
            l3_total += 1
            if rev.undone_by_revision is not None:
                l3_undone += 1

        is_auto_mutation = rev.actor != "user" and rev.trigger_kind not in (
            "init",
            "undo",
        )

        for patch in rev.patches:
            op = patch.get("op")

            # Track created near leaves & detours from patch history
            for draft in _iter_created_chunks(patch):
                cid = str(draft.get("id") or "")
                if not cid:
                    continue
                if not draft.get("is_composite", False) and (
                    draft.get("horizon_tier", "near") == "near"
                ):
                    near_leaf_ids.add(cid)
                if op == "push_detour":
                    target_id = str(patch.get("target_chunk_id") or "")
                    if target_id:
                        detour_target_by_id[cid] = target_id
                    kps = set(draft.get("kp_refs") or [])
                    if kps:
                        detour_kp_refs_by_id.setdefault(cid, set()).update(kps)

            # M2: Non-user churn on existing near chunks (reorder / meta edit / skip)
            if is_auto_mutation:
                if op == "update_chunk_meta":
                    cid = str(patch.get("chunk_id") or "")
                    if cid in near_leaf_ids:
                        churned_near_events += 1
                elif op == "reorder_chunks":
                    ordered_ids = [
                        str(x)
                        for x in (patch.get("ordered_ids") or [])
                        if str(x) in near_leaf_ids
                    ]
                    churned_near_events += len(ordered_ids)
                elif op == "transition_status" and patch.get("to_status") == "skipped":
                    cid = str(patch.get("chunk_id") or "")
                    if cid in near_leaf_ids:
                        churned_near_events += 1

            # Lifecycle transitions for M3 & M6
            if op == "transition_status":
                cid = str(patch.get("chunk_id") or "")
                to_status = str(patch.get("to_status") or "")
                if to_status == "paused" and patch.get("checkpoint") is not None:
                    paused_with_checkpoint.add(cid)
                elif to_status == "active" and cid in paused_with_checkpoint:
                    resumed_after_checkpoint.add(cid)
                elif to_status == "completed":
                    if cid in resumed_after_checkpoint:
                        completed_after_resume.add(cid)
                    if cid in detour_target_by_id:
                        detour_completed_at[cid] = rev.created_at
                    target_completed_after[cid] = rev.created_at

    # --- M3: Detour resolution rate ------------------------------------------
    ev_outcomes = list(evidence_outcomes or [])
    detour_num = 0
    detour_den = 0
    for detour_id, done_at in detour_completed_at.items():
        detour_den += 1
        target_id = detour_target_by_id[detour_id]
        target_done_at = target_completed_after.get(target_id)
        resolved = target_done_at is not None and target_done_at >= done_at
        if not resolved:
            target_chunk = chunk_by_id.get(target_id)
            if target_chunk is not None and target_chunk.status in (
                "completed",
                "archived",
            ):
                resolved = True
        if not resolved and ev_outcomes:
            kp_set = detour_kp_refs_by_id.get(detour_id, set())
            if kp_set:
                resolved = any(
                    ev.verdict == "correct"
                    and ev.independent
                    and ev.created_at >= done_at
                    and (ev.item_id in kp_set or ev.item_label in kp_set)
                    for ev in ev_outcomes
                )
        if resolved:
            detour_num += 1

    # --- M4a: L2 proposal acceptance rate ------------------------------------
    accepted = sum(1 for p in proposals if p.status == "accepted")
    rejected = sum(1 for p in proposals if p.status == "rejected")
    pending = sum(1 for p in proposals if p.status == "pending")

    # --- M5: Offline NO_OP savings rate --------------------------------------
    pc_traces = list(precheck_traces or [])
    m5_num = sum(1 for t in pc_traces if t.decision == "NO_OP" and not t.llm_called)
    m5_den = len(pc_traces)

    # --- M6: Checkpoint resume completion rate -------------------------------
    m6_den = len(resumed_after_checkpoint)
    m6_num = len(completed_after_resume)

    return MetricSummary(
        first_pass_validation=RatioStat(numerator=m1_num, denominator=m1_den),
        plan_churn=RatioStat(
            numerator=churned_near_events,
            denominator=len(near_leaf_ids) if ordered_revs else 0,
        ),
        detour_resolution=RatioStat(numerator=detour_num, denominator=detour_den),
        proposal_acceptance=RatioStat(
            numerator=accepted, denominator=accepted + rejected
        ),
        l3_undo=RatioStat(numerator=l3_undone, denominator=l3_total),
        offline_noop_savings=RatioStat(numerator=m5_num, denominator=m5_den),
        checkpoint_resume=RatioStat(numerator=m6_num, denominator=m6_den),
        rule_violation_counts=dict(sorted(rule_counts.items())),
        planner_calls_by_use_case=dict(sorted(use_case_counts.items())),
        pending_proposals_count=pending,
        total_revisions=len(ordered_revs),
    )


def aggregate_scenario_metrics(scenarios: list[ScenarioResult]) -> MetricSummary:
    """Roll up numerator/denominator totals across multiple scenarios honestly."""
    totals: dict[str, list[int]] = {
        spec[0]: [0, 0] for spec in METRIC_SPECS
    }
    rules: Counter[str] = Counter()
    use_cases: Counter[str] = Counter()
    pending = 0
    total_revs = 0

    for sc in scenarios:
        m = sc.metrics
        for field_name, _, _, _ in METRIC_SPECS:
            stat: RatioStat = getattr(m, field_name)
            totals[field_name][0] += stat.numerator
            totals[field_name][1] += stat.denominator
        rules.update(m.rule_violation_counts)
        use_cases.update(m.planner_calls_by_use_case)
        pending += m.pending_proposals_count
        total_revs += m.total_revisions

    return MetricSummary(
        first_pass_validation=RatioStat(
            numerator=totals["first_pass_validation"][0],
            denominator=totals["first_pass_validation"][1],
        ),
        plan_churn=RatioStat(
            numerator=totals["plan_churn"][0],
            denominator=totals["plan_churn"][1],
        ),
        detour_resolution=RatioStat(
            numerator=totals["detour_resolution"][0],
            denominator=totals["detour_resolution"][1],
        ),
        proposal_acceptance=RatioStat(
            numerator=totals["proposal_acceptance"][0],
            denominator=totals["proposal_acceptance"][1],
        ),
        l3_undo=RatioStat(
            numerator=totals["l3_undo"][0],
            denominator=totals["l3_undo"][1],
        ),
        offline_noop_savings=RatioStat(
            numerator=totals["offline_noop_savings"][0],
            denominator=totals["offline_noop_savings"][1],
        ),
        checkpoint_resume=RatioStat(
            numerator=totals["checkpoint_resume"][0],
            denominator=totals["checkpoint_resume"][1],
        ),
        rule_violation_counts=dict(sorted(rules.items())),
        planner_calls_by_use_case=dict(sorted(use_cases.items())),
        pending_proposals_count=pending,
        total_revisions=total_revs,
    )


def evaluate_thresholds(
    metrics: MetricSummary,
    *,
    overrides: dict[str, float] | None = None,
) -> list[ThresholdResult]:
    """Check M1-M6 against default (or overridden) health thresholds."""
    custom = overrides or {}
    results: list[ThresholdResult] = []
    for field_name, label, direction, default_th in METRIC_SPECS:
        th = custom.get(field_name, default_th)
        stat: RatioStat = getattr(metrics, field_name)
        val = stat.rate
        if val is None:
            status = "no_sample"
        elif direction == "higher_is_better":
            status = "pass" if val >= th else "fail"
        else:
            status = "pass" if val <= th else "fail"
        results.append(
            ThresholdResult(
                metric=field_name,
                label=label,
                direction=direction,
                threshold=th,
                value=val,
                formatted=stat.format_pct(),
                status=status,
            )
        )
    return results


def render_markdown_report(report: EvalReport) -> str:
    """Render a concise human-readable Markdown report from `EvalReport`."""
    lines = [
        f"# Seria Eval Report — {report.label} ({report.mode})",
        f"- Generated: {report.generated_at.isoformat(timespec='seconds')}",
        f"- Overall: {'PASS' if report.all_passed else 'FAIL'}",
        f"- Total Revisions: {report.metrics.total_revisions} | Pending Proposals: {report.metrics.pending_proposals_count}",
        "",
        "## Core Metrics (M1-M6)",
        "| Metric | Value | Threshold | Status |",
        "| --- | --- | --- | --- |",
    ]
    for th in report.thresholds:
        op = ">=" if th.direction == "higher_is_better" else "<="
        lines.append(
            f"| {th.label} | {th.formatted} | {op} {th.threshold * 100:.0f}% | {th.status.upper()} |"
        )

    if report.metrics.rule_violation_counts:
        lines.extend(["", "## Rule Violation Histogram"])
        for rule, count in report.metrics.rule_violation_counts.items():
            lines.append(f"- `{rule}`: {count}")

    if report.replay is not None:
        lines.extend(
            [
                "",
                "## Ledger Replay Verification",
                f"- Replayed: {report.replay.replayed_count} revisions (final rev {report.replay.final_revision})",
                f"- Contiguous: {report.replay.contiguous} | Terminal Mutations: {report.replay.terminal_mutations}",
            ]
        )
        for err in report.replay.errors:
            lines.append(f"- ERROR: {err}")

    if report.scenarios:
        lines.extend(
            [
                "",
                "## Scenarios",
                "| Scenario | Result | Replay | Failures |",
                "| --- | --- | --- | --- |",
            ]
        )
        for sc in report.scenarios:
            fail_str = "; ".join(sc.failures) if sc.failures else "—"
            lines.append(
                f"| `{sc.name}` | {'PASS' if sc.passed else 'FAIL'} | "
                f"{'OK' if sc.replay_ok else 'BROKEN'} | {fail_str} |"
            )

    return "\n".join(lines) + "\n"
