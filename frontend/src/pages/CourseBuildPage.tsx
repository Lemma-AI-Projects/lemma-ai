import { useCallback, useMemo } from 'react'
import { Navigate, useLocation, useNavigate, useParams } from 'react-router-dom'

import { CourseBuildView, parseCourseBuildStart } from '@/features/coursePlanner'

// 建课页。两个网址共用：
// - /courses/new：刚从首页过来，带着那句话和课程设置（location.state），还没有课程编号；
//   后端建好课之后 replace 成下面这个，刷新、过几天回来都靠它。
// - /courses/:courseId/build：这门课的建课页。
export function CourseBuildPage() {
  const { courseId } = useParams<{ courseId: string }>()
  const location = useLocation()
  const navigate = useNavigate()
  const state: unknown = location.state
  const start = useMemo(
    () => (courseId ? null : parseCourseBuildStart(state)),
    [courseId, state]
  )

  const handleStarted = useCallback(
    (id: string) => navigate(`/courses/${id}/build`, { replace: true }),
    [navigate]
  )
  const handleLeave = useCallback(() => navigate('/home'), [navigate])

  if (!courseId && !start) {
    return <Navigate to="/home" replace />
  }

  return (
    <CourseBuildView
      courseId={courseId}
      start={start}
      onStarted={handleStarted}
      onLeave={handleLeave}
    />
  )
}
