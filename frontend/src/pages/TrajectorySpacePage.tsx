import { useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'

import { SeriaCanvasEvolutionView } from '@/features/learn-space/seria/SeriaCanvasEvolutionView'
import { useSeriaCanvasProjectionQuery } from '@/features/learn-space/seria/seriaApi'
import { TrajectoryTimeline } from '@/features/learn-space/trajectory/TrajectoryTimeline'
import { useTrajectoryQuery } from '@/features/learn-space/trajectory/trajectoryApi'
import { useProjectQuery } from '@/features/project/projectApi'
import { cn } from '@/lib/utils'

type TrajectoryTab = 'timeline' | 'seria_canvas'

/**
 * 轨迹（Trajectory）的真实路由页 —— **只做取数**，画由 `TrajectoryTimeline` 与
 * `SeriaCanvasEvolutionView` 负责。
 *
 * 拆成两层是**为了能被验**：这一层要 token（本机没有），那一层只收 props，
 * 所以 `/preview/trajectory-events` 能用同一段代码渲染给大家看。
 *
 * ⚠️ 这里是只读的：没有"生成"、没有"重新分析"、没有轮询。
 * 轨迹不是算出来的，是读出来的 —— 空间一变，下一次打开自然不一样。
 */
export function TrajectorySpacePage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const [tab, setTab] = useState<TrajectoryTab>('timeline')

  const projectQuery = useProjectQuery(id)
  const trajectoryQuery = useTrajectoryQuery(id)
  const canvasQuery = useSeriaCanvasProjectionQuery(id)

  const spaceName = projectQuery.data?.name ?? ''

  return (
    <div className="min-h-screen bg-white dark:bg-zinc-950">
      <div className="mx-auto flex max-w-3xl items-center justify-between gap-3 px-8 pt-5">
        <div className="inline-flex rounded-full bg-zinc-100 p-0.5 text-[11.5px] dark:bg-zinc-900">
          <button
            type="button"
            onClick={() => setTab('timeline')}
            className={cn(
              'rounded-full px-3 py-1 font-medium transition-colors',
              tab === 'timeline'
                ? 'bg-white text-zinc-900 shadow-xs dark:bg-zinc-800 dark:text-zinc-100'
                : 'text-zinc-500 hover:text-zinc-800 dark:text-zinc-400'
            )}
          >
            事实时间轴
          </button>
          <button
            type="button"
            onClick={() => setTab('seria_canvas')}
            className={cn(
              'rounded-full px-3 py-1 font-medium transition-colors',
              tab === 'seria_canvas'
                ? 'bg-white text-zinc-900 shadow-xs dark:bg-zinc-800 dark:text-zinc-100'
                : 'text-zinc-500 hover:text-zinc-800 dark:text-zinc-400'
            )}
          >
            Seria 序列演进
          </button>
        </div>

        <Link
          to={`/learn-spaces/${id}`}
          className="text-[12px] text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100"
        >
          回到空间
        </Link>
      </div>

      {tab === 'timeline' ? (
        <TrajectoryTimeline
          spaceName={spaceName}
          data={trajectoryQuery.data}
          isPending={trajectoryQuery.isPending}
          isError={trajectoryQuery.isError}
          backTo={`/learn-spaces/${id}`}
        />
      ) : (
        <div className="mx-auto max-w-3xl px-8 py-6">
          <div className="flex items-baseline gap-2">
            <h1 className="truncate text-base font-medium">{spaceName || '　'}</h1>
            <span className="text-[11px] text-zinc-400">Seria 序列演进</span>
          </div>
          <p className="mt-2 text-[12px] text-zinc-500">
            按轨道展示已完成的历史节点、当前学习前沿与补救绕路回弹链（已完成历史不可改写）。
          </p>
          <SeriaCanvasEvolutionView
            projection={canvasQuery.data}
            isPending={canvasQuery.isPending}
            isError={canvasQuery.isError}
            onInspectChunk={() => navigate(`/learn-spaces/${id}/focus`)}
          />
        </div>
      )}
    </div>
  )
}
