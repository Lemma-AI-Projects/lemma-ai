import { useState } from 'react'
import {
  ArrowUpRight,
  Circle,
  CircleAlert,
  CircleCheck,
  Globe,
  LoaderCircle,
} from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import {
  Trace,
  TraceCollapsible,
  TraceCollapsibleContent,
  TraceCollapsibleTrigger,
  TraceIcon,
  TraceLine,
  TraceTitle,
} from '@/components/ui/trace'
import { cn } from '@/lib/utils'
import type {
  ConversationProcess as ConversationProcessData,
  ConversationProcessDetail,
  ConversationProcessStep,
  ConversationProcessStepStatus,
} from './types'

function StatusIcon({ status }: { status: ConversationProcessStepStatus }) {
  if (status === 'running') return <LoaderCircle className="animate-spin" />
  if (status === 'error') return <CircleAlert />
  if (status === 'pending') return <Circle />
  return <CircleCheck />
}

// 流程里的一行：状态图标加一句话。汇总和每一步用的都是它。
function ProcessLine({
  status,
  title,
}: {
  status: ConversationProcessStepStatus
  title: string
}) {
  return (
    // 做完的行不带状态：Trace 的行只区分进行中、失败、未开始。
    <TraceLine status={status === 'done' ? undefined : status}>
      <TraceIcon>
        <StatusIcon status={status} />
      </TraceIcon>
      <TraceTitle>{title}</TraceTitle>
    </TraceLine>
  )
}

function ProcessStepDetail({
  detail,
  failed,
}: {
  detail: ConversationProcessDetail
  failed: boolean
}) {
  if (detail.type === 'links') {
    return (
      <Trace>
        {detail.links.map((link) => (
          <a key={link.url} href={link.url} target="_blank" rel="noreferrer">
            <TraceLine>
              <TraceIcon>
                <Globe />
              </TraceIcon>
              <TraceTitle>
                {link.title}
                <span className="sr-only">（在新标签页打开）</span>
              </TraceTitle>
              <TraceIcon>
                <ArrowUpRight />
              </TraceIcon>
            </TraceLine>
          </a>
        ))}
      </Trace>
    )
  }

  if (detail.type === 'tags') {
    return (
      <div className="flex flex-wrap gap-1.5">
        {detail.tags.map((tag) => (
          <Badge key={tag} variant="secondary">
            {tag}
          </Badge>
        ))}
      </div>
    )
  }

  return (
    <p className={cn('text-sm whitespace-pre-wrap', failed && 'text-destructive')}>
      {detail.text}
    </p>
  )
}

function ProcessStep({ step }: { step: ConversationProcessStep }) {
  // 用户点过之后以用户的为准；没点过时，正在进行的那一步摊开（内容边做边出来），做完收起。
  const [open, setOpen] = useState<boolean>()
  const line = <ProcessLine status={step.status} title={step.title} />

  if (!step.detail) {
    return line
  }

  return (
    <TraceCollapsible
      open={open ?? (step.status === 'running' || Boolean(step.defaultOpen))}
      onOpenChange={setOpen}
    >
      <TraceCollapsibleTrigger>{line}</TraceCollapsibleTrigger>
      <TraceCollapsibleContent>
        <ProcessStepDetail detail={step.detail} failed={step.status === 'error'} />
      </TraceCollapsibleContent>
    </TraceCollapsible>
  )
}

// 对话里的一段运行流程：一行汇总，展开是一步一步做了什么；带内容的步骤还能再展开一层。
// 进行中自动展开，开始给出正文时收起；用户点过之后以用户的为准。
//
// V2：和 V1 相比，每一行只有状态图标和一句话，标题后面不再跟补充。
export function ConversationProcessV2({
  defaultOpen = false,
  process,
}: {
  // 一开始就展开，不等到进行中。
  defaultOpen?: boolean
  process: ConversationProcessData
}) {
  const [open, setOpen] = useState<boolean | undefined>(defaultOpen ? true : undefined)

  return (
    <Trace>
      <TraceCollapsible
        open={open ?? process.status === 'running'}
        onOpenChange={setOpen}
      >
        <TraceCollapsibleTrigger>
          <ProcessLine status={process.status} title={process.title} />
        </TraceCollapsibleTrigger>
        <TraceCollapsibleContent>
          <Trace>
            {process.steps.map((step) => (
              <ProcessStep key={step.id} step={step} />
            ))}
          </Trace>
        </TraceCollapsibleContent>
      </TraceCollapsible>
    </Trace>
  )
}
