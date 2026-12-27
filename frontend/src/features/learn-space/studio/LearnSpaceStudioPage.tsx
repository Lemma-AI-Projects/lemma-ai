import { ArrowLeft, Moon, Sun } from 'lucide-react'
import { Link, useParams } from 'react-router-dom'

import { useProjectQuery } from '@/features/project/projectApi'
import '@/features/learn-space/studio/studio.css'
import { studioAssets } from './studioAssets'
import { useStudioShellStore } from './studioStore'

/**
 * Learn Space Studio 并行灰度入口（/learn-spaces/:id/studio）。
 *
 * M0 仅提供作用域隔离的空壳容器：验证样式、主题与字体不会污染全站，
 * 也不改动既有 `/learn-spaces/:id` 工作台。M1 起在壳内接入 LeftRail、
 * 视角切换、命令面板与真实 Global Agent SSE。
 */
export function LearnSpaceStudioPage() {
  const { id } = useParams<{ id: string }>()
  const theme = useStudioShellStore((state) => state.theme)
  const toggleTheme = useStudioShellStore((state) => state.toggleTheme)
  const { data: project, isLoading, isError } = useProjectQuery(id)

  const title = project?.name ?? (isLoading ? '加载学习空间…' : '学习空间')

  return (
    <div
      className={`learn-space-studio studio-ambient-bg${
        theme === 'dark' ? ' dark' : ''
      }`}
      data-studio-project={id}
      style={{ colorScheme: theme }}
    >
      <div className="relative flex h-full w-full flex-col items-center justify-center px-6">
        <div className="liquid-glass-surface relative w-full max-w-lg rounded-3xl p-8 text-center">
          <img
            src={studioAssets.logo}
            alt="Lemma"
            className="mx-auto mb-4 h-10 w-10 rounded-xl object-contain"
          />
          <p className="font-mono-tabular mb-2 text-[11px] uppercase tracking-[0.22em] text-[color:var(--ink-muted)]">
            Learn Space Studio · M0
          </p>
          <h1 className="font-display text-2xl font-semibold text-[color:var(--ink-primary)]">
            {title}
          </h1>
          <p className="mx-auto mt-3 max-w-sm text-sm leading-relaxed text-[color:var(--ink-secondary)]">
            {isError
              ? '未能读取该学习空间，请确认链接有效或返回学习空间工作台。'
              : '新一代 Studio 壳层已挂载于独立灰度路由；后续阶段将逐步接入真实数据与 Seria 编排。'}
          </p>

          <div className="mt-6 flex items-center justify-center gap-3">
            <Link
              to={id ? `/learn-spaces/${id}` : '/learn-spaces'}
              className="inline-flex items-center gap-1.5 rounded-full border border-[color:var(--hairline)] px-4 py-2 text-xs font-medium text-[color:var(--ink-secondary)] transition-colors hover:text-[color:var(--ink-primary)]"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              返回学习空间工作台
            </Link>
            <button
              type="button"
              onClick={toggleTheme}
              className="inline-flex items-center gap-1.5 rounded-full border border-[color:var(--hairline)] px-4 py-2 text-xs font-medium text-[color:var(--ink-secondary)] transition-colors hover:text-[color:var(--ink-primary)]"
              aria-label="切换 Studio 主题"
            >
              {theme === 'dark' ? (
                <Sun className="h-3.5 w-3.5" />
              ) : (
                <Moon className="h-3.5 w-3.5" />
              )}
              {theme === 'dark' ? '浅色' : '深色'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
