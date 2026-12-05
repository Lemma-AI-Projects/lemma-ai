import { useState } from 'react'
import { Brain, LoaderCircle } from 'lucide-react'

import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from '@/components/ui/trace'

// 这一轮回答走到哪了：
// - thinking：还没有任何输出（正文、卡片都没有）。后端这时可能在思考，也可能在调用工具，
//   工具调用没有事件，前端分不出来，都算在这里；
// - answering：已经有输出，这一轮还没结束；
// - done：这一轮结束了。
export type ConversationThinkingPhase = 'thinking' | 'answering' | 'done'

const TITLES: Record<ConversationThinkingPhase, string> = {
  thinking: '正在思考',
  answering: '正在回答',
  done: '已思考',
}

// 一轮回答顶上的那一行（V3）：这一轮没结束时它一直在转，后端不发事件的那几段也有东西可看；
// 展开是思考的内容。还没有输出时自动展开，开始有输出就收起，用户点过之后以用户的为准。
// 这一轮结束后，没有思考内容的话这一行就不留了。
export function ConversationThinkingV3({
  phase,
  text,
}: {
  phase: ConversationThinkingPhase
  // 思考的内容，边想边变长。
  text: string
}) {
  const [open, setOpen] = useState<boolean>()
  const running = phase !== 'done'

  if (!running && text.length === 0) {
    return null
  }

  const line = (
    <TraceLine status={running ? 'running' : undefined}>
      <TraceIcon>{running ? <LoaderCircle className="animate-spin" /> : <Brain />}</TraceIcon>
      <TraceTitle>{TITLES[phase]}</TraceTitle>
    </TraceLine>
  )

  return (
    <Trace data-conversation-thinking="">
      {text.length === 0 ? (
        line
      ) : (
        <TraceCollapsible open={open ?? phase === 'thinking'} onOpenChange={setOpen}>
          <TraceCollapsibleTrigger>{line}</TraceCollapsibleTrigger>
          <TraceCollapsibleContent className="text-sm whitespace-pre-wrap">
            {text}
          </TraceCollapsibleContent>
        </TraceCollapsible>
      )}
    </Trace>
  )
}
