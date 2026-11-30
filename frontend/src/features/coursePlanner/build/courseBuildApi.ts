import {
  useMutation,
  useMutationState,
  useQuery,
  useQueryClient,
  type MutationState,
} from '@tanstack/react-query'

import { coursesListQueryKey } from '@/features/course'
import { apiClient } from '@/lib/apiClient'
import { retryBusyOrServerError } from '@/lib/apiErrors'
import { isNotFoundError, retryUnlessClientError, signOutOn401 } from '@/lib/apiUtils'
import { coursesQueryRootKey } from '@/lib/queryKeys'

// 建课的接口（backend/api/v1/course_builds.py、courses.py）。线上格式是 camelCase。

export type BuildStep =
  | 'intake'
  | 'answer_round1'
  | 'followup'
  | 'answer_round2'
  | 'draw_map'
  | 'cross_check_map'
  | 'arrange_syllabus'
  | 'review'
  | 'done'

export type BuildStatus = 'running' | 'waiting_user' | 'failed' | 'done'

export interface BuildError {
  code: string
  /** 检查不过时最后一次查出的问题原文；别的失败是空的。 */
  problems: string[]
}

export interface BuildQuestion {
  id: string
  question: string
  /** 不含「自己写」，那一行由页面加。 */
  options: string[]
  answer: string | null
}

export interface BuildRound {
  round: number
  questions: BuildQuestion[]
}

/** 建课状态（GET /courses/{id}/build）。 */
export interface CourseBuild {
  courseId: string
  step: BuildStep
  status: BuildStatus
  error: BuildError | null
  originalRequest: string
  /** 课程名；课表写完之前是 null。 */
  name: string | null
  /** 只在两个答题步骤有：现在等用户答的这一轮。 */
  questionnaire: BuildRound | null
  /** 已经交了的每一轮，按先后；没有题的那一轮不在里面。 */
  submittedRounds: BuildRound[]
  updatedAt: string
}

export interface StartCourseBody {
  text: string
  volume: 'light' | 'medium' | 'deep'
  /** 不带就是不排期。 */
  schedule?: { weekdays: number[]; period: 'none' | '2w' | '1m' | 'date'; endDate: string }
  /** 同一个 requestId 再发一次，回来的还是同一门课。 */
  requestId: string
}

export interface AnswersBody {
  answers: { questionId: string; answer: string }[]
  submit: boolean
}

export interface KnowledgeMapData {
  points: { id: string; name: string }[]
  /** 学 after 之前要会 before。 */
  edges: { before: string; after: string }[]
}

export interface SyllabusLessonData {
  id: string
  number: number
  title: string
  goal: string
  weight: number
  points: { id: string; name: string }[]
}

export interface SyllabusData {
  name: string | null
  chapters: {
    id: string
    name: string
    units: { id: string; name: string; lessons: SyllabusLessonData[] }[]
  }[]
}

/** 这门课的日程（GET /courses/{id}/schedule）。日子都是 yyyy-MM-dd。 */
export interface CourseScheduleData {
  /** 和 POST /courses 的 schedule 同一个形状；null 是不排期。 */
  plan: { weekdays: number[]; period: 'none' | '2w' | '1m' | 'date'; endDate: string } | null
  periodStart: string | null
  /** 周期的最后一天；不限周期时是 null。 */
  periodEnd: string | null
  lessons: { lessonId: string; number: number; plannedDate: string; status: 'done' | 'overdue' | 'todo' }[]
}

/** 一条回答最多多少字（后端 AnswerIn）。 */
export const ANSWER_MAX_LENGTH = 500
/** 原话最多多少字（后端 StartCourseIn）。 */
export const REQUEST_MAX_LENGTH = 2000

const POLL_INTERVAL_MS = 2000

export function courseBuildQueryKey(courseId: string) {
  return [...coursesQueryRootKey, courseId, 'build'] as const
}

function knowledgeMapQueryKey(courseId: string) {
  return [...coursesQueryRootKey, courseId, 'knowledge-map'] as const
}

function syllabusQueryKey(courseId: string) {
  return [...coursesQueryRootKey, courseId, 'syllabus'] as const
}

function courseScheduleQueryKey(courseId: string) {
  return [...coursesQueryRootKey, courseId, 'schedule'] as const
}

async function getBuild(courseId: string): Promise<CourseBuild> {
  const { data } = await signOutOn401(
    apiClient.get<CourseBuild>(`/api/v1/courses/${courseId}/build`)
  )
  return data
}

/**
 * 建课状态。AI 的步骤在后台跑（status 是 running）时每 2 秒读一次，等用户、失败、
 * 完成或者课程没了就停。标签页在后台时不读，切回来马上读一次。
 */
export function useCourseBuildQuery(courseId: string | undefined) {
  return useQuery({
    queryKey: courseBuildQueryKey(courseId ?? 'none'),
    queryFn: () => getBuild(courseId as string),
    enabled: Boolean(courseId),
    // 每次回到这一页都重新读：别的标签页可能已经往下走了，或者把课删了。
    staleTime: 0,
    refetchOnWindowFocus: true,
    refetchInterval: (query) =>
      query.state.data?.status === 'running' && !isNotFoundError(query.state.error)
        ? POLL_INTERVAL_MS
        : false,
    retry: retryUnlessClientError,
  })
}

export function useKnowledgeMapQuery(courseId: string, enabled: boolean) {
  return useQuery({
    queryKey: knowledgeMapQueryKey(courseId),
    queryFn: async () => {
      const { data } = await signOutOn401(
        apiClient.get<KnowledgeMapData>(`/api/v1/courses/${courseId}/knowledge-map`)
      )
      return data
    },
    enabled,
    // 这一版写进去就不再改。
    staleTime: Infinity,
    retry: retryUnlessClientError,
  })
}

export function useSyllabusQuery(courseId: string, enabled: boolean) {
  return useQuery({
    queryKey: syllabusQueryKey(courseId),
    queryFn: async () => {
      const { data } = await signOutOn401(
        apiClient.get<SyllabusData>(`/api/v1/courses/${courseId}/syllabus`)
      )
      return data
    },
    enabled,
    staleTime: Infinity,
    retry: retryUnlessClientError,
  })
}

/** 每节课排在哪天。后端先处理过期，等锁超时（409 resource_busy）时自动再试。 */
export function useCourseScheduleQuery(courseId: string, enabled: boolean) {
  return useQuery({
    queryKey: courseScheduleQueryKey(courseId),
    queryFn: async () => {
      const { data } = await signOutOn401(
        apiClient.get<CourseScheduleData>(`/api/v1/courses/${courseId}/schedule`)
      )
      return data
    },
    enabled,
    retry: retryBusyOrServerError,
  })
}

/**
 * 动作的响应就是最新的建课状态，直接写进缓存。发出前先停掉进行中的读取，
 * 晚到的旧结果不会盖掉它。
 */
function useWriteBuild() {
  const queryClient = useQueryClient()
  return {
    cancel: (courseId: string) =>
      queryClient.cancelQueries({ queryKey: courseBuildQueryKey(courseId) }),
    write: (build: CourseBuild) =>
      queryClient.setQueryData(courseBuildQueryKey(build.courseId), build),
    refetch: (courseId: string) =>
      queryClient.invalidateQueries({ queryKey: courseBuildQueryKey(courseId) }),
    invalidateList: () => queryClient.invalidateQueries({ queryKey: coursesListQueryKey }),
  }
}

function startCourseMutationKey(requestId: string) {
  return [...coursesQueryRootKey, 'start', requestId] as const
}

/**
 * 新建课程并开始建课（POST /courses，202）。结果用 useStartCourseState 读：
 * 这个请求是建课页一挂载就发的，StrictMode 二次挂载后 useMutation 自己的状态会和
 * 请求断开，一直停在进行中。
 */
export function useStartCourseMutation(requestId: string) {
  const builds = useWriteBuild()
  return useMutation({
    mutationKey: startCourseMutationKey(requestId),
    mutationFn: async (body: StartCourseBody) => {
      const { data } = await signOutOn401(apiClient.post<CourseBuild>('/api/v1/courses', body))
      return data
    },
    // 没有页面盯着它时也留着结果，失败行不会过几分钟自己变回「正在提交…」。
    gcTime: Infinity,
    onSuccess: (build) => {
      builds.write(build)
      void builds.invalidateList()
    },
  })
}

/** 这一次发送（requestId）最近一次请求的状态；还没发出时是 undefined。 */
export function useStartCourseState(
  requestId: string
): MutationState<CourseBuild, Error, StartCourseBody, unknown> | undefined {
  const states = useMutationState({
    filters: { mutationKey: startCourseMutationKey(requestId), exact: true },
    select: (mutation) =>
      mutation.state as MutationState<CourseBuild, Error, StartCourseBody, unknown>,
  })
  return states.at(-1)
}

/**
 * 存一轮的回答；submit 为真时交这一轮（202，下一个 AI 步骤开始）。
 * 只有交卷的响应写进缓存：单存的响应可能比交卷的晚到，写进去会把步骤倒回去。
 */
export function useSaveAnswersMutation(courseId: string) {
  const builds = useWriteBuild()
  return useMutation({
    mutationFn: async ({ round, body }: { round: number; body: AnswersBody }) => {
      if (body.submit) await builds.cancel(courseId)
      const { data } = await signOutOn401(
        apiClient.put<CourseBuild>(
          `/api/v1/courses/${courseId}/build/questionnaire/rounds/${round}/answers`,
          body
        )
      )
      return data
    },
    onSuccess: (build, { body }) => {
      if (body.submit) builds.write(build)
    },
  })
}

/** 失败的 AI 步骤从头再跑一次（202）。不是失败状态时什么都不变。 */
export function useRetryBuildMutation(courseId: string) {
  const builds = useWriteBuild()
  return useMutation({
    mutationFn: async () => {
      await builds.cancel(courseId)
      const { data } = await signOutOn401(
        apiClient.post<CourseBuild>(`/api/v1/courses/${courseId}/build/retry`)
      )
      return data
    },
    onSuccess: builds.write,
    onError: () => void builds.refetch(courseId),
  })
}

/**
 * 确认并排进日程，两件事一起成或一起不成。成功就是 done；日程锁忙时 409
 * resource_busy，什么都没变，再点一次。
 */
export function useConfirmBuildMutation(courseId: string) {
  const builds = useWriteBuild()
  return useMutation({
    mutationFn: async () => {
      await builds.cancel(courseId)
      const { data } = await signOutOn401(
        apiClient.post<CourseBuild>(`/api/v1/courses/${courseId}/build/confirm`)
      )
      return data
    },
    onSuccess: (build) => {
      builds.write(build)
      void builds.invalidateList()
    },
    // 另一个标签页可能已经确认了：读一次最新的。
    onError: () => void builds.refetch(courseId),
  })
}
