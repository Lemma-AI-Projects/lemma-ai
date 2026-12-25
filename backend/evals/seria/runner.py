"""Benchmark runner (`deterministic` & `live` LLM modes) + snapshot auditor."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Literal

from evals.seria.metrics import (
    aggregate_scenario_metrics,
    compute_ledger_metrics,
    evaluate_thresholds,
)
from evals.seria.replay import replay_revisions
from evals.seria.scenarios import (
    DEFAULT_KNOWN_METHODS,
    GOLDEN_SCENARIOS,
    DeterministicStubAdapter,
    PlannerAdapter,
    ScenarioConfig,
)
from evals.seria.types import (
    EvalReport,
    PlannerAttemptTrace,
    SpaceAuditSnapshot,
)
from seria import (
    LearnerStateSignal,
    PatchBatchRequest,
    SeriaState,
    SeriaValidationError,
)


@dataclass(frozen=True)
class EvalRunConfig:
    mode: Literal["deterministic", "live"] = "deterministic"
    label: str = "seria-p4-deterministic"
    detour_cooldown_minutes: int = 15
    struggle_streak_threshold: int = 2
    offline_daily_cap: int = 2
    min_near_horizon: int = 2
    active_grace_minutes: int = 5


class LiveLLMPlannerAdapter:
    """Routes benchmark planner hooks to real `ai/seria/planner.py` (opt-in `--mode live`).

    Imports `ai.*` lazily inside methods so deterministic benchmarks and offline
    audits never load model clients or require API keys.
    """

    async def expand(
        self,
        state: SeriaState,
        *,
        scenario: str,
        space_name: str,
        milestone_id: str,
        actor: str,
        trigger_kind: str,
    ) -> tuple[PatchBatchRequest, PlannerAttemptTrace]:
        from ai.methods import method_names
        from ai.seria.planner import plan_expand_patches

        t0 = time.perf_counter()
        violated: list[str] = []
        try:
            req = await plan_expand_patches(
                state,
                space_name=space_name,
                milestone_id=milestone_id,
                actor=actor,  # type: ignore[arg-type]
                trigger_kind=trigger_kind,
                known_methods=method_names(),
            )
            ms = round((time.perf_counter() - t0) * 1000, 2)
            return (
                req,
                PlannerAttemptTrace(
                    scenario=scenario,
                    use_case="seria_expand",
                    attempt_count=1,
                    first_pass_valid=True,
                    final_valid=True,
                    violated_rules=violated,
                    latency_ms=ms,
                ),
            )
        except SeriaValidationError as exc:
            violated = [v.rule for v in exc.violations]
            raise

    async def detour(
        self,
        state: SeriaState,
        *,
        scenario: str,
        space_name: str,
        target_chunk_id: str,
        confusion_summary: str,
        kp_ref: str | None,
    ) -> tuple[PatchBatchRequest, PlannerAttemptTrace]:
        from ai.methods import method_names
        from ai.seria.planner import plan_detour_patches

        t0 = time.perf_counter()
        req = await plan_detour_patches(
            state,
            space_name=space_name,
            target_chunk_id=target_chunk_id,
            confusion_summary=confusion_summary,
            kp_ref=kp_ref,
            known_methods=method_names(),
        )
        ms = round((time.perf_counter() - t0) * 1000, 2)
        return (
            req,
            PlannerAttemptTrace(
                scenario=scenario,
                use_case="seria_detour",
                attempt_count=1,
                first_pass_valid=True,
                final_valid=True,
                latency_ms=ms,
            ),
        )

    async def replan(
        self,
        state: SeriaState,
        *,
        scenario: str,
        space_name: str,
        signals: LearnerStateSignal,
    ) -> tuple[PatchBatchRequest | None, bool, PlannerAttemptTrace]:
        from ai.methods import method_names
        from ai.seria.planner import plan_replan_patches

        t0 = time.perf_counter()
        req, force_l2 = await plan_replan_patches(
            state,
            space_name=space_name,
            signals=signals,
            known_methods=method_names(),
        )
        ms = round((time.perf_counter() - t0) * 1000, 2)
        return (
            req,
            force_l2,
            PlannerAttemptTrace(
                scenario=scenario,
                use_case="seria_replan",
                attempt_count=1,
                first_pass_valid=True,
                final_valid=True,
                latency_ms=ms,
            ),
        )


async def run_benchmark(
    config: EvalRunConfig | None = None,
    *,
    scenario_names: list[str] | None = None,
    adapter: PlannerAdapter | None = None,
    threshold_overrides: dict[str, float] | None = None,
) -> EvalReport:
    """Run all (or selected) Golden scenarios and produce a full `EvalReport`."""
    cfg = config or EvalRunConfig()
    resolved_adapter: PlannerAdapter = adapter or (
        LiveLLMPlannerAdapter() if cfg.mode == "live" else DeterministicStubAdapter()
    )
    sc_cfg = ScenarioConfig(
        detour_cooldown_minutes=cfg.detour_cooldown_minutes,
        struggle_streak_threshold=cfg.struggle_streak_threshold,
        offline_daily_cap=cfg.offline_daily_cap,
        min_near_horizon=cfg.min_near_horizon,
        active_grace_minutes=cfg.active_grace_minutes,
    )

    selected = scenario_names or list(GOLDEN_SCENARIOS.keys())
    unknown = [s for s in selected if s not in GOLDEN_SCENARIOS]
    if unknown:
        raise ValueError(
            f"unknown scenarios: {', '.join(unknown)}; "
            f"available: {', '.join(GOLDEN_SCENARIOS.keys())}"
        )

    results = []
    for name in selected:
        results.append(await GOLDEN_SCENARIOS[name](resolved_adapter, sc_cfg))

    agg = aggregate_scenario_metrics(results)
    thresholds = evaluate_thresholds(agg, overrides=threshold_overrides)

    return EvalReport(
        label=cfg.label,
        mode=cfg.mode,
        generated_at=datetime.now(UTC),
        config_snapshot=asdict(cfg),
        metrics=agg,
        thresholds=thresholds,
        scenarios=results,
    )


def audit_snapshot(
    snapshot: SpaceAuditSnapshot,
    *,
    label: str | None = None,
    known_methods: tuple[str, ...] | list[str] | None = None,
    threshold_overrides: dict[str, float] | None = None,
) -> EvalReport:
    """Pure offline audit of a `SpaceAuditSnapshot` (replay + M2-M6 metrics)."""
    methods = known_methods if known_methods is not None else DEFAULT_KNOWN_METHODS
    replayed_state, verification = replay_revisions(
        snapshot.space_id,
        snapshot.user_id,
        snapshot.revisions,
        known_methods=methods,
    )
    chunks = snapshot.chunks or list(replayed_state.chunks.values())
    metrics = compute_ledger_metrics(
        revisions=snapshot.revisions,
        proposals=snapshot.proposals,
        chunks=chunks,
        evidence_outcomes=snapshot.evidence_outcomes,
    )
    thresholds = evaluate_thresholds(metrics, overrides=threshold_overrides)
    return EvalReport(
        label=label or (snapshot.space_name or str(snapshot.space_id)),
        mode="audit",
        generated_at=snapshot.captured_at,
        config_snapshot={
            "space_id": str(snapshot.space_id),
            "current_revision": snapshot.current_revision,
        },
        metrics=metrics,
        thresholds=thresholds,
        replay=verification,
    )
