import { ListX } from 'lucide-react'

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
import type { QuestionnaireQuestion } from '../questionnaire/questionnaire'

// 被关闭的问卷（V3）：用户没有交、直接打了字，这份问卷就不能再交了。
// 留在发问卷的那条消息里的一行，展开是当时的题目和选项。
export function ConversationQuestionnaireClosedV3({
  questions,
}: {
  questions: QuestionnaireQuestion[]
}) {
  return (
    <Trace>
      <TraceCollapsible>
        <TraceCollapsibleTrigger>
          <TraceLine>
            <TraceIcon>
              <ListX />
            </TraceIcon>
            <TraceTitle>问卷已关闭</TraceTitle>
          </TraceLine>
        </TraceCollapsibleTrigger>
        <TraceCollapsibleContent className="flex flex-col gap-3">
          {questions.map((question) => (
            <div key={question.id} className="flex flex-col gap-1.5">
              <p className="text-sm">{question.title}</p>
              <div className="flex flex-wrap gap-1.5">
                {question.options.map((option) => (
                  <Badge key={option} variant="secondary">
                    {option}
                  </Badge>
                ))}
              </div>
            </div>
          ))}
        </TraceCollapsibleContent>
      </TraceCollapsible>
    </Trace>
  )
}
