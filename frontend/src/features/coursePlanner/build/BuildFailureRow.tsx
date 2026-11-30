import { RotateCw } from 'lucide-react'

import { Button } from '@/components/ui/button'

/**
 * 某一步没有成功时消息流里的一行：红字，后面一个小按钮（重试、回首页）。
 * 和对话页出错的那一行同一个样子。检查不过时后端给的问题原文只在开发环境里列出来。
 */
export function BuildFailureRow({
  action,
  problems = [],
  text,
}: {
  action?: {
    label: string
    onClick: () => void
    /** 点了之后还在等结果：按钮变灰，写 pendingLabel。 */
    pending?: boolean
    pendingLabel?: string
    /** 重试类的按钮前面带一个转圈的图标。 */
    retry?: boolean
  }
  problems?: string[]
  text: string
}) {
  return (
    <div className="flex flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-3">
        <p role="alert" className="text-sm text-destructive">
          {text}
        </p>
        {action ? (
          <Button
            type="button"
            variant="outline"
            size="xs"
            disabled={action.pending}
            className="rounded-full bg-transparent"
            onClick={action.onClick}
          >
            {action.retry ? <RotateCw className="size-3" /> : null}
            {action.pending ? (action.pendingLabel ?? action.label) : action.label}
          </Button>
        ) : null}
      </div>
      {import.meta.env.DEV && problems.length > 0 ? (
        <ul className="list-disc pl-4 text-[12px] leading-5 text-zinc-400">
          {problems.map((problem) => (
            <li key={problem}>{problem}</li>
          ))}
        </ul>
      ) : null}
    </div>
  )
}
