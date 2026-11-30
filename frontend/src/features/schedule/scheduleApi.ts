import { useQueries, type UseQueryResult } from '@tanstack/react-query'

import { apiClient } from '@/lib/apiClient'
import { retryBusyOrServerError } from '@/lib/apiErrors'
import { signOutOn401 } from '@/lib/apiUtils'
import { splitDateRange } from './dateRanges'

/** 日程里的一件事（GET /schedule/tasks 的一项）。日子都是 yyyy-MM-dd。 */
export interface PlacedTask {
  id: string
  /** 谁放进来的：kind 是来源的种类（课程是 "course"），id 是那个来源自己的编号（课程编号）。 */
  source: { kind: string; id: string }
  /** 来源自己的事项编号，课程是课的编号。 */
  itemRef: string
  /** 一整句标题；课程放的是「课程名 · 第 N 课 课的标题」。 */
  title: string
  weight: number
  sequence: number | null
  plannedDate: string
  originalPlannedDate: string
  /** 0..1 */
  progress: number
  completedAt: string | null
  status: 'done' | 'overdue' | 'todo'
}

function scheduleTasksQueryKey(start: string, end: string) {
  return ['schedule', 'tasks', start, end] as const
}

async function getScheduleTasks(start: string, end: string): Promise<PlacedTask[]> {
  const { data } = await signOutOn401(
    apiClient.get<PlacedTask[]>('/api/v1/schedule/tasks', { params: { start, end } })
  )
  return data
}

// 模块级的函数：combine 不变时，结果没变就还是上一次的那个对象。
function combineTasks(results: UseQueryResult<PlacedTask[]>[]) {
  return {
    data: results.every((result) => result.isSuccess)
      ? results.flatMap((result) => result.data ?? [])
      : undefined,
    isError: results.some((result) => result.isError),
  }
}

/**
 * [start, end] 里的全部任务。接口一次最多查 366 天，更长的一段切开分几次查，再拼起来。
 * 「今天」由后端算，处理过期等锁超时（409 resource_busy）时自动再试。
 */
export function usePlacedTasksQuery({
  start,
  end,
  enabled,
}: {
  start: string
  end: string
  enabled: boolean
}) {
  return useQueries({
    queries: splitDateRange(start, end).map((range) => ({
      queryKey: scheduleTasksQueryKey(range.start, range.end),
      queryFn: () => getScheduleTasks(range.start, range.end),
      enabled,
      retry: retryBusyOrServerError,
    })),
    combine: combineTasks,
  })
}
