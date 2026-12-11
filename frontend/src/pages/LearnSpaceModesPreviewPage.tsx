import { useSearchParams } from 'react-router-dom'

import { LearnSpaceModesView } from '@/features/learn-space-modes/LearnSpaceModesView'
import { parseMode } from '@/features/learn-space-modes/learnSpaceModes'

/**
 * 三视角切换骨架的免登录评审页 —— `/preview/learn-space-modes`。
 *
 * 页面壳只负责 URL ↔ props：mode 从 ?mode= 读，点 tab 写回 URL。
 * 呈现层没有 hook，可离屏渲染断言。
 *
 * 与已有入口的关系：不替换 `/preview/learn-space-grid`、`/preview/space-canvas`
 * 或 `/preview/user-trajectory`。那些各验各的东西；这一条只验「三个模式能不能切」。
 */
export function LearnSpaceModesPreviewPage() {
  const [params, setParams] = useSearchParams()
  const mode = parseMode(params.get('mode'))

  return (
    <LearnSpaceModesView
      mode={mode}
      onModeChange={(next) => setParams({ mode: next }, { replace: true })}
    />
  )
}
