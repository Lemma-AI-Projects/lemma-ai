"""Export the computed samples of the whiteboard-course handoff docs as JSON
test fixtures.

Run (from backend/; needs node >= 22.18 for TypeScript type stripping):
    uv run python scripts/export_handoff_samples.py --canvases-dir <dir with the *.canvas.tsx files>

Each handoff canvas keeps its logic and sample data above a "数据结构…的文字"
section. That part is cut out verbatim, a few print statements are appended,
and node runs it; the output lands in tests/<module>/fixtures/. The JSON is
committed, so tests need neither node nor the canvas directory. Re-run this
script whenever a handoff doc changes.

Days are plain integers in the output (day 0 = the Monday the doc starts on).
"""

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Doc:
    canvas: str
    end_marker: str
    printer: str
    output: Path


_LIBRARY_PRINTER = """
const reorder = (l: Lesson): Lesson => (l.title === "位移与时间" ? { ...l, kps: ["位移公式", "面积表示位移", "速度位移关系"] } : l);
const out = {
  names: NAMES,
  edges: EDGES,
  syllabus: SCHED,
  map_cases: {
    ok: mapProblems(NAMES, EDGES),
    extra_reverse_edge: mapProblems(NAMES, [...EDGES, ["v–t 图像", "速度公式"]]),
    extra_isolated_point: mapProblems([...NAMES, "打点计时器"], EDGES),
  },
  syllabus_cases: {
    ok: schedProblems(SCHED, NAMES, EDGES),
    missing_slope: schedProblems(mapLessons(SCHED, (l) => ({ ...l, kps: l.kps.filter((k) => k !== "斜率") })), NAMES, EDGES),
    swapped_in_lesson_6: schedProblems(mapLessons(SCHED, reorder), NAMES, EDGES),
  },
  trials: TRIALS,
  lessons: LESSONS.map((l) => {
    const p = lessonPre(l);
    return {
      number: l.no,
      title: l.title,
      weight: l.kps.length,
      points: l.kps,
      direct: p.direct.map((k) => ({ name: k, lesson_number: lessonNoOf(k) })),
      all: p.all,
    };
  }),
  counts: { chapters: VIEW.length, units: UNIT_COUNT, lessons: LESSONS.length, points: NAMES.length, edges: EDGES.length },
};
console.log(JSON.stringify(out, null, 2));
"""

_SCHEDULE_PRINTER = """
const tasksOut = (tasks: Task[]) => tasks.map((x) => ({ course: x.course, number: x.no, title: x.title, weight: x.size, day: x.day, progress: x.progress }));
const weekOut = (tasks: Task[], week: number, today: number | null) =>
  WEEK.map((_, k) => {
    const d = week * 7 + k;
    return {
      day: d,
      study_day: isStudy(d),
      tasks: tasks.filter((x) => x.day === d).map((x) => ({ course: x.course, number: x.no, status: today === null ? null : stateOf(x, today) })),
      load: loadOf(tasks, d),
    };
  });
const out = {
  comfort: COMFORT,
  today: TODAY_SAT,
  moved_to: MOVED_TO,
  tasks_start: tasksOut(TASKS_START),
  tasks_sat_before: tasksOut(TASKS_SAT_BEFORE),
  tasks_sat_after: tasksOut(TASKS_SAT_AFTER),
  weeks: {
    start_week1: weekOut(TASKS_START, 0, null),
    sat_before_week1: weekOut(TASKS_SAT_BEFORE, 0, TODAY_SAT),
    sat_after_week2: weekOut(TASKS_SAT_AFTER, 1, TODAY_SAT),
  },
  load_week2_weekdays: [7, 8, 9, 10, 11].map((d) => ({ day: d, load: loadOf(TASKS_SAT_AFTER, d) })),
};
console.log(JSON.stringify(out, null, 2));
"""

_SCHEDULING_PRINTER = """
const loadName = (load: Load): string => (load === MATH ? "math" : "none");
const first = [NO_LOAD, MATH].flatMap((load) =>
  PERIODS.map((x) => {
    const p = schedule(WS, 0, x.end, load);
    return { load: loadName(load), period: x.label, start: 0, end: x.end, days: p.days, peak: p.peak };
  }),
);
const relevel = [
  { key: "甲", weights: restWs(2), numbers: restNos(2), start: A_TODAY, end: LIN_END, load: "none", plan: A_PLAN },
  { key: "乙", weights: B_WS, numbers: restNos(2), start: A_TODAY, end: LIN_END, load: "none", plan: B_PLAN },
  { key: "丙", weights: restWs(2), numbers: restNos(2), start: C_TODAY, end: LIN_END, load: "none", plan: C_PLAN },
  { key: "丁", weights: restWs(6), numbers: restNos(6), start: D_TODAY, end: EX_END, load: "none", plan: D_PLAN },
  { key: "戊", weights: restWs(2), numbers: restNos(2), start: E_TODAY, end: LIN_END, load: "math", plan: E_PLAN },
].map(({ plan, ...rest }) => ({ ...rest, days: plan.days, peak: plan.peak }));
const out = {
  comfort: COMFORT,
  two_weeks_days: DAYS_2W,
  one_month_days: DAYS_1M,
  study_weekdays: [0, 1, 2, 3, 4],
  weights: WS,
  math_load: MATH,
  first,
  lin_plan: { days: LIN_PLAN.days, peak: LIN_PLAN.peak },
  with_math_one_month: { days: E_BASE.days, peak: E_BASE.peak },
  relevel,
  a_same: A_SAME,
  walkthrough_two_weeks_math: {
    start: 0,
    end: EX_END,
    slots: EX_SLOTS.map((s) => ({ day: s.d, existing: s.e })),
    level: EX_LEVEL,
    ideal_amounts: EX_SLOTS.map((s) => Math.max(0, EX_LEVEL - s.e)),
    ideal_days: EX_IDEAL,
    days: EX_PLAN.days,
    totals: EX_SLOTS.map(exTotal),
    flat: EX_FLAT,
    peak: EX_PLAN.peak,
  },
  walkthrough_unlimited: { start: 0, tried: OPEN_PLAN.tried, days: OPEN_PLAN.days, peak: OPEN_PLAN.peak },
};
console.log(JSON.stringify(out, null, 2));
"""

_BUILDER_PRINTER = """
const edgesOut = (es: Edge[]) => es.map(([a, b]) => ({ before: a, after: b }));
const questionnaire = (words: string, rows: QaRow[]) => ({
  words,
  rows: rows.map((r) => ({ step: r.step, slot: r.slot, question: r.q, options: r.opts ?? null, answer: r.a, own: r.own ?? false })),
  slots_missing: slotsMissing(rows),
  round1_count: qaCount(rows, "② 第一轮"),
  round2_count: qaCount(rows, "④ 第二轮"),
  qa_count: rows.length,
  need_text: needText(words, rows),
});
const out = {
  volume_points: { light: VOLUME_KPS["轻度"], medium: VOLUME_KPS["中度"], deep: VOLUME_KPS["深度"] },
  round2_range: [R2_MIN, R2_MAX],
  retries: RETRY,
  max_lessons_per_unit: UNIT_MAX,
  slots: SLOTS.map(([s]) => s),
  settings: {
    lin: { volume: "medium", weekdays: [0, 1, 2, 3, 4], period: "1m", lines: setupLines(LIN_SETUP), volume_line: volumeLine(LIN_SETUP) },
    zhou: { volume: "deep", weekdays: [], period: "none", lines: setupLines(ZHOU_SETUP), volume_line: volumeLine(ZHOU_SETUP) },
  },
  questionnaires: { lin: questionnaire(LIN_WORDS, LIN_QA), zhou: questionnaire(ZHOU_WORDS, ZHOU_QA) },
  names: NAMES,
  edges: {
    draft: edgesOut(E_DRAFT),
    one: edgesOut(E_ONE),
    two: edgesOut(E_TWO),
    checked: edgesOut(E_CHECKED),
  },
  map_problems: {
    draft: checkMap(NAMES, E_DRAFT, LIN_RANGE),
    one: checkMap(NAMES, E_ONE, LIN_RANGE),
    two: checkMap(NAMES, E_TWO, LIN_RANGE),
    checked: checkMap(NAMES, E_CHECKED, LIN_RANGE),
  },
  gaps: GAPS.map((g) => ({ kind: g.kind, a: g.a, b: g.b, ruling: RULINGS[`${g.a}|${g.b}`] ?? null })),
  syllabus: SCHED,
  syllabus_problems: {
    draft: checkSched(SCHED_DRAFT, NAMES, E_CHECKED),
    ok: checkSched(SCHED, NAMES, E_CHECKED),
  },
  syllabus_draft: SCHED_DRAFT,
};
console.log(JSON.stringify(out, null, 2));
"""

DOCS: dict[str, Doc] = {
    "course_library": Doc(
        canvas="lemma-course-library-handoff.canvas.tsx",
        end_marker="数据结构和样例的文字",
        printer=_LIBRARY_PRINTER,
        output=BACKEND / "tests" / "course_library" / "fixtures" / "handoff_samples.json",
    ),
    "schedule": Doc(
        canvas="lemma-schedule-system-handoff.canvas.tsx",
        end_marker="数据结构和样例的文字",
        printer=_SCHEDULE_PRINTER,
        output=BACKEND / "tests" / "schedule" / "fixtures" / "handoff_samples.json",
    ),
    "course_scheduling": Doc(
        canvas="lemma-course-scheduling-handoff.canvas.tsx",
        end_marker="数据结构和伪代码的文字",
        printer=_SCHEDULING_PRINTER,
        output=BACKEND / "tests" / "course_scheduling" / "fixtures" / "handoff_samples.json",
    ),
    "course_builder": Doc(
        canvas="lemma-sentence-to-schedule-handoff.canvas.tsx",
        end_marker="小部件",
        printer=_BUILDER_PRINTER,
        output=BACKEND / "tests" / "course_builder" / "fixtures" / "handoff_samples.json",
    ),
}


def logic_section(source: str, end_marker: str) -> str:
    """The canvas lines after the `const MONO` line, up to the comment banner
    that opens the "数据结构…的文字" section. Fails loudly when the layout of
    the doc no longer matches."""
    lines = source.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith("const MONO")) + 1
    marker = next(i for i, line in enumerate(lines) if end_marker in line)
    end = max(i for i in range(marker) if lines[i].startswith("/* ---"))
    return "\n".join(lines[start:end])


def export(doc: Doc, canvases_dir: Path) -> None:
    source = (canvases_dir / doc.canvas).read_text("utf-8")
    program = logic_section(source, doc.end_marker) + "\n" + doc.printer
    result = subprocess.run(
        ["node", "--input-type=module-typescript", "-"],
        input=program,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise SystemExit(f"node failed for {doc.canvas}:\n{result.stderr}")
    data = json.loads(result.stdout)
    data = {"source": doc.canvas, **data}
    doc.output.parent.mkdir(parents=True, exist_ok=True)
    doc.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print(f"wrote {doc.output.relative_to(BACKEND)}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--canvases-dir", required=True, type=Path)
    parser.add_argument("--only", choices=sorted(DOCS), action="append")
    args = parser.parse_args()
    for name in args.only or sorted(DOCS):
        export(DOCS[name], args.canvases_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
