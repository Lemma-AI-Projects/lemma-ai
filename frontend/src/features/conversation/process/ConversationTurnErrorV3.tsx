import { CircleAlert, RotateCw } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Trace, TraceIcon, TraceLine, TraceTitle } from '@/components/ui/trace'

// 一轮回答出错之后的那一行（V3）。能一键重试时带「重试」；
// 不能时（这一轮什么都没留下，话已经还给输入框）只有这一行。
export function ConversationTurnErrorV3({
  message,
  onRetry,
}: {
  message: string
  onRetry?: () => void
}) {
  return (
    <div className="flex items-center gap-3">
      <Trace className="w-auto">
        <TraceLine status="error">
          <TraceIcon>
            <CircleAlert />
          </TraceIcon>
          <TraceTitle>{message}</TraceTitle>
        </TraceLine>
      </Trace>
      {onRetry ? (
        <Button
          type="button"
          variant="outline"
          size="xs"
          className="rounded-full bg-transparent"
          onClick={onRetry}
        >
          <RotateCw className="size-3" />
          重试
        </Button>
      ) : null}
    </div>
  )
}
