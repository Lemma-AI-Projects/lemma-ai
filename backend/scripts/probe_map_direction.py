"""探路: which way the knowledge map's edges point.

The real drawing call (course_builder.draw_map, the live prompt and route),
小林 and 小周 from the handoff doc, `--runs` maps each. Nothing is written
to a course; ledger rows are real.

One measure per map: the share of edges whose `before` comes earlier in the
point list than its `after`. A map listed in learning order with edges
pointing the right way is near 1; one with every edge written backwards is
0. 正 at FORWARD_AT_LEAST or more, 整张反 at REVERSED_AT_MOST or less,
部分反 in between. It assumes the point list is in learning order: a map
with both the list and the edges backwards reads as 正.

Run (from backend/):
    uv run python scripts/probe_map_direction.py --user-id <uuid> --label baseline
"""

import argparse
import asyncio
import json
import logging
import statistics
import sys
import time
import uuid
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from ai import AIUseCase, init_ai_runtime, shutdown_ai_runtime  # noqa: E402
from ai.config import get_routes  # noqa: E402
from core.aio import drain_protected_writes  # noqa: E402
from core.database import engine  # noqa: E402
from services import course_builder  # noqa: E402
from services.course_library import KnowledgeMapInput  # noqa: E402
from tests.course_builder import samples as s  # noqa: E402

FORWARD_AT_LEAST = 0.8
REVERSED_AT_MOST = 0.2
RETRIES = 2  # the builder's check_retries
SAMPLES = ("lin", "zhou")


def log(line: str) -> None:
    print(line, flush=True)


def forward_share(knowledge_map: KnowledgeMapInput) -> float | None:
    """Edges whose before is listed earlier than their after, over all edges
    between listed points; None without such edges."""
    position = {name: index for index, name in enumerate(knowledge_map.points)}
    pairs = [(position[e.before], position[e.after]) for e in knowledge_map.edges if e.before in position and e.after in position]
    if not pairs:
        return None
    return sum(1 for before, after in pairs if before < after) / len(pairs)


def verdict(share: float | None) -> str:
    if share is None:
        return "判不了"
    if share >= FORWARD_AT_LEAST:
        return "正"
    if share <= REVERSED_AT_MOST:
        return "整张反"
    return "部分反"


class CheckLog(logging.Handler):
    """The builder's 'output failed the check' lines, to count redos per call."""

    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(record.getMessage())


async def draw(sample: str, run: int, user_id: uuid.UUID, semaphore: asyncio.Semaphore, checks: CheckLog) -> dict[str, Any]:
    doc = s.samples()
    settings = doc["settings"][sample]
    point_range = tuple(doc["volume_points"][settings["volume"]])
    course_id = uuid.uuid4()
    call = course_builder.AICall(course_id=course_id, user_id=user_id, retries=RETRIES)
    result: dict[str, Any] = {"sample": sample, "run": run}
    async with semaphore:
        started = time.monotonic()
        try:
            knowledge_map = await course_builder.draw_map(
                call,
                need=doc["questionnaires"][sample]["need_text"],
                volume_line=settings["volume_line"],
                point_range=point_range,  # type: ignore[arg-type]
            )
        except Exception as error:  # noqa: BLE001 — a failed call is a result here
            result.update(error=getattr(error, "code", type(error).__name__), problems=getattr(error, "problems", None))
            knowledge_map = None
        result["seconds"] = round(time.monotonic() - started, 1)
    result["redos"] = sum(1 for line in checks.lines if str(course_id) in line)
    if knowledge_map is not None:
        share = forward_share(knowledge_map)
        result.update(
            points=list(knowledge_map.points),
            edges=[[e.before, e.after] for e in knowledge_map.edges],
            forward_share=None if share is None else round(share, 3),
            verdict=verdict(share),
        )
    else:
        result["verdict"] = "失败"
    share_text = "-" if result.get("forward_share") is None else f"{result['forward_share']:.2f}"
    log(
        f"  [{sample}#{run}] {result['seconds']}s redos={result['redos']} "
        f"points={len(result.get('points', []))} edges={len(result.get('edges', []))} forward={share_text} -> {result['verdict']}"
        + (f" error={result['error']}" if "error" in result else "")
    )
    return result


def summary(results: list[dict[str, Any]]) -> dict[str, Any]:
    def counts(rows: list[dict[str, Any]]) -> dict[str, int]:
        out: dict[str, int] = {}
        for row in rows:
            out[row["verdict"]] = out.get(row["verdict"], 0) + 1
        return out

    seconds = [r["seconds"] for r in results if "error" not in r]
    return {
        "runs": len(results),
        "verdicts": counts(results),
        "by_sample": {sample: counts([r for r in results if r["sample"] == sample]) for sample in SAMPLES},
        "seconds": {
            "median": round(statistics.median(seconds), 1) if seconds else None,
            "max": max(seconds) if seconds else None,
            "by_sample": {
                sample: round(statistics.median([r["seconds"] for r in results if r["sample"] == sample and "error" not in r]), 1)
                for sample in SAMPLES
                if any(r["sample"] == sample and "error" not in r for r in results)
            },
        },
        "redos": {"total": sum(r["redos"] for r in results), "maps_redone": sum(1 for r in results if r["redos"])},
        "not_forward": [
            {"map": f"{r['sample']}#{r['run']}", "verdict": r["verdict"], "forward_share": r.get("forward_share")}
            for r in results
            if r["verdict"] != "正"
        ],
    }


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-id", required=True, type=uuid.UUID)
    parser.add_argument("--label", required=True, help="the round's name, e.g. baseline / prompt")
    parser.add_argument("--runs", type=int, default=10, help="maps per sample")
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--report", default=None)
    args = parser.parse_args()
    report = Path(args.report or f"/tmp/lemma_p4/direction_{args.label}.json")
    report.parent.mkdir(parents=True, exist_ok=True)
    checks = CheckLog()
    builder_log = logging.getLogger("lemma.course_builder.ai_steps")
    builder_log.setLevel(logging.INFO)
    builder_log.addHandler(checks)
    init_ai_runtime()
    route = get_routes()[AIUseCase.COURSE_MAP_DRAW][0]
    log(f"round {args.label}: course_map_draw on {route.platform}:{route.model} ({route.timeout_s}s), {args.runs} maps per sample, {args.concurrency} at once")
    semaphore = asyncio.Semaphore(args.concurrency)
    try:
        results = await asyncio.gather(
            *(draw(sample, run, args.user_id, semaphore, checks) for run in range(1, args.runs + 1) for sample in SAMPLES)
        )
    finally:
        await drain_protected_writes()
        await shutdown_ai_runtime()
        await engine.dispose()
    results = sorted(results, key=lambda r: (SAMPLES.index(r["sample"]), r["run"]))
    result = {"label": args.label, "summary": summary(results), "maps": results}
    log("\n== summary\n" + json.dumps(result["summary"], ensure_ascii=False, indent=2))
    report.write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    log(f"report written to {report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
