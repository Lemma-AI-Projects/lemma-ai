import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import { apiClient } from '@/lib/apiClient'
import { retryUnlessClientError, signOutOn401 } from '@/lib/apiUtils'
import { coursesQueryRootKey } from '@/lib/queryKeys'

/** GET /courses 的一项：最新的在前，删除了的不在里面。 */
export interface CourseSummary {
  id: string
  /** 课程名；课表写完之前是 null。 */
  name: string | null
  volume: 'light' | 'medium' | 'deep'
  /** 用户在首页说的那句话。 */
  originalRequest: string
  status: 'building' | 'confirmed'
  confirmedAt: string | null
  counts: {
    chapters: number
    units: number
    lessons: number
    points: number
    edges: number
  }
}

export const coursesListQueryKey = [...coursesQueryRootKey, 'list'] as const

async function getCourses(): Promise<CourseSummary[]> {
  const { data } = await signOutOn401(apiClient.get<CourseSummary[]>('/api/v1/courses'))
  return data
}

export function useCoursesQuery() {
  return useQuery({
    queryKey: coursesListQueryKey,
    queryFn: getCourses,
    retry: retryUnlessClientError,
  })
}

/** 删除一门课（重复删除也是成功）。日程里它没完成的任务由后端一起撤走。 */
export function useDeleteCourseMutation() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (variables: { courseId: string }) => {
      await signOutOn401(apiClient.delete(`/api/v1/courses/${variables.courseId}`))
    },
    onSuccess: (_data, variables) => {
      // 这门课的建课状态这时多半还挂在页面上：先停掉进行中的请求，页面离开后自然回收。
      void queryClient.cancelQueries({
        queryKey: [...coursesQueryRootKey, variables.courseId],
      })
      void queryClient.invalidateQueries({ queryKey: coursesListQueryKey })
    },
  })
}
