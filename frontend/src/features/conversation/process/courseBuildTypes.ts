// 课程卡片（V3 起）的前端视图模型：后台生成到了哪一步，每一步展开有什么可看。
//
// step 和 status 的取值照后端的建课状态来，只会出现这几种组合：
//   draw_map / arrange_syllabus / revise  ×  running / failed
//   review                                ×  running / waiting_user
//   done                                  ×  done
// review 配 running：内容已经写好，后台往对话里写的介绍和问卷还没写完。
// revise 和 review 配 running 是后端 12 月 3 日晚上加的，V3 到 V5 的课程卡片不认得。
// 前端还没有接建课接口。接入真实数据时以交接单为准重新映射，不要把这里的形态当成契约。

// 画知识地图、排课、按意见修改、等用户过目、已确认。
export type CourseBuildStep = 'draw_map' | 'arrange_syllabus' | 'revise' | 'review' | 'done'

export type CourseBuildStatus = 'running' | 'waiting_user' | 'failed' | 'done'

export interface CourseBuildError {
  // 失败的原因代码，比如 stalled、ai_timeout、ai_output_rejected。
  code: string
  // 检查不过时逐条的原因，原话；别的失败是空的。
  problems: string[]
}

export interface CourseBuildState {
  step: CourseBuildStep
  status: CourseBuildStatus
  error: CourseBuildError | null
}

export interface CourseBuildLesson {
  // 第几课。
  number: number
  title: string
}

export interface CourseBuildUnit {
  name: string
  lessons: CourseBuildLesson[]
}

export interface CourseBuildChapter {
  name: string
  units: CourseBuildUnit[]
}

// 一节课排在哪天。
export interface CourseBuildScheduledLesson {
  number: number
  title: string
  // yyyy-MM-dd
  date: string
}

// ---------- 一次后台运行（V10 起，对应 BuildRunOut / BuildOut） ----------

export type CourseBuildRunKind = 'build' | 'retry' | 'revise'

export type CourseBuildRunResult = 'running' | 'succeeded' | 'unchanged' | 'failed' | 'abandoned'

export interface CourseBuildRunRevision {
  // 用户的修改意见原文。
  words: string
  // 和上一版比改了什么，每条一句；只有真正改了课程的那一次运行有值。
  changes: string[]
  // 没照做的地方和原因，每条一句。
  unmet: string[]
}

export interface CourseBuildRun {
  runId: string
  kind: CourseBuildRunKind
  result: CourseBuildRunResult
  // 停在哪一步、为什么停：只有 failed 和 abandoned 有值。
  failedStep: CourseBuildStep | null
  error: CourseBuildError | null
  // 做修改的运行（revise，或重做修改的 retry）才有值；生成和重做生成的 retry 是 null。
  revision: CourseBuildRunRevision | null
}

export interface CourseBuildView extends CourseBuildState {
  runId: string | null
  kind: CourseBuildRunKind | null
  runs: CourseBuildRun[]
}
