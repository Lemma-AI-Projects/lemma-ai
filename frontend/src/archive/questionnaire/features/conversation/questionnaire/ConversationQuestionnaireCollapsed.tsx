import { useLayoutEffect, useRef } from 'react'
import { ChevronRight } from 'lucide-react'

import {
  DOCK_EASING,
  DOCK_EXIT_DURATION,
  prefersReducedMotion,
} from '@/archive/questionnaire/features/conversation/conversationDockMotion'
import {
  countAnsweredQuestions,
  type QuestionnaireDraft,
  type QuestionnaireQuestion,
} from './questionnaire'

// 问卷收起之后留在消息流里的一行：停在第几题、那道题的题干，点一下回到问卷。
// 收起只是把输入框让出来（比如先问点别的），已经答的题和停在的位置都还在。
//
// 出现时从 0 长到自己的高度，和输入框上方的问卷面板收回去是同一个时长、同一条曲线：
// 看上去是问卷从输入框上方落进了消息流里。`className` 加在外面这一层上，
// 需要和上一条消息拉开的间距写成内边距传进来，它才会跟着一起长出来。
export function ConversationQuestionnaireCollapsed({
  className,
  draft,
  index,
  onRestore,
  questions,
}: {
  className?: string
  draft: QuestionnaireDraft
  index: number
  onRestore: () => void
  questions: QuestionnaireQuestion[]
}) {
  const rootRef = useRef<HTMLDivElement>(null)
  const started = countAnsweredQuestions(questions, draft) > 0

  useLayoutEffect(() => {
    const root = rootRef.current
    if (!root || prefersReducedMotion()) return undefined
    const animation = root.animate(
      [
        { height: '0px', opacity: 0 },
        { height: `${root.offsetHeight}px`, opacity: 1 },
      ],
      { duration: DOCK_EXIT_DURATION, easing: DOCK_EASING }
    )
    return () => animation.cancel()
  }, [])

  return (
    // 外层只管高度，间距（className）放在里面这一层：
    // 内边距直接加在外层的话，高度压不到 0，一出现就先占掉那一截。
    <div ref={rootRef} className="overflow-hidden">
      <div className={className}>
        {/* 外层会裁掉超出去的部分，所以焦点环画在按钮里面。 */}
        <button
          type="button"
          onClick={onRestore}
          className="group flex w-full items-center gap-3 rounded-2xl border border-zinc-200/80 px-4 py-2.5 text-left outline-none transition-colors hover:bg-zinc-100 focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-inset"
        >
          <span className="shrink-0 text-[13px] leading-6 text-zinc-500 tabular-nums">
            {index + 1} / {questions.length}
          </span>
          <span className="min-w-0 flex-1 truncate text-[15px] leading-6 text-zinc-900">
            {questions[index].title}
          </span>
          <span className="flex shrink-0 items-center gap-0.5 text-[14px] leading-6 text-zinc-500 transition-colors group-hover:text-zinc-950">
            {started ? '继续回答' : '开始回答'}
            <ChevronRight className="size-4" />
          </span>
        </button>
      </div>
    </div>
  )
}
