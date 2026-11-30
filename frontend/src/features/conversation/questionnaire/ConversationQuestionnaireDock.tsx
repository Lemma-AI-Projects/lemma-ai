import {
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  type ComponentProps,
  type ReactNode,
} from 'react'
import { Check, ChevronLeft, ChevronRight, Minus, PenLine } from 'lucide-react'

import { AnimatedHeight } from '@/components/AnimatedHeight'
import { cn } from '@/lib/utils'
import { QuestionnaireCustomRow } from './ConversationQuestionnaireCustomRow'
import {
  countAnsweredQuestions,
  getCustomAnswers,
  getQuestionAnswers,
  type QuestionnaireDraft,
  type QuestionnaireQuestion,
} from './questionnaire'

// 选项行：整行可点。面板垫在浅灰托盘上。
const OPTION_ROW_CLASS_NAME =
  'group flex w-full items-start gap-2.5 rounded-lg px-2.5 py-[7px] text-left text-[14.5px] leading-[22px] text-zinc-900 outline-none transition-colors hover:bg-black/[0.045] focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-inset'
// 选中的行垫一层比托盘深一点的灰，像是按下去了。单选、多选一样。
const OPTION_ROW_SELECTED_CLASS_NAME = 'bg-black/[0.07] hover:bg-black/[0.07]'
// 多选题里相邻的两行都勾上时连成一整块：行与行之间那 2px 的缝用同一种灰填上
// （画在后一行的 ::before 上），而不是把行挪到一起，勾上、去掉时别的行不会跟着动。
const OPTION_ROW_JOINT_CLASS_NAME =
  'relative rounded-t-none before:absolute before:inset-x-0 before:-top-0.5 before:h-0.5 before:bg-black/[0.07]'

// 选项行首的圆形标记，单选、多选同一个大小：
// - 单选是一枚浅灰的圆，里面是快捷键字母（自己写的回答放一支笔）；
// - 多选是一个空心圆圈。
// 选中之后两种题是同一个样子：圆消失，原位只剩一个对勾。
const OPTION_MARK_CLASS_NAME =
  'mt-px inline-flex size-5 shrink-0 items-center justify-center rounded-full transition-[background-color,color,box-shadow] duration-150'
// 单选的字母圆：里面的字，和没选中时那层浅灰。
const LETTER_MARK_TEXT_CLASS_NAME = 'text-[11px] leading-none font-medium'
const LETTER_MARK_IDLE_CLASS_NAME = 'bg-zinc-200/80 text-zinc-600'

// 第 N 个选项的快捷键字母：A、B、C……
function optionLetter(index: number) {
  return String.fromCharCode(65 + index)
}

// 页眉里的图标按钮：上一题、下一题、收起。
function HeaderButton({ className, ...props }: ComponentProps<'button'>) {
  return (
    <button
      type="button"
      {...props}
      className={cn(
        'inline-flex size-7 shrink-0 items-center justify-center rounded-full text-zinc-500 outline-none transition-colors hover:bg-black/[0.05] hover:text-zinc-950 focus-visible:ring-2 focus-visible:ring-zinc-300 disabled:pointer-events-none disabled:text-zinc-300',
        className
      )}
    />
  )
}

// 单选选项行首的标记：字母，或者别的小图标。选中后圆和字母都消失，原位只剩一个对勾。
function OptionLetterMark({
  children,
  selected,
}: {
  children: ReactNode
  selected: boolean
}) {
  return (
    <span
      aria-hidden
      className={cn(
        OPTION_MARK_CLASS_NAME,
        'relative',
        LETTER_MARK_TEXT_CLASS_NAME,
        selected ? 'text-zinc-950' : LETTER_MARK_IDLE_CLASS_NAME
      )}
    >
      {/* 字母和对勾叠在同一个位置，选中时一个淡出、一个从小到大出现。 */}
      <span
        className={cn(
          'inline-flex transition-opacity duration-150 motion-reduce:transition-none',
          selected && 'opacity-0'
        )}
      >
        {children}
      </span>
      <Check
        className={cn(
          'absolute inset-0 m-auto size-4 transition-[opacity,scale] duration-150 ease-out motion-reduce:transition-none',
          selected ? 'scale-100 opacity-100' : 'scale-50 opacity-0'
        )}
        strokeWidth={2.5}
      />
    </span>
  )
}

// 多选选项行首的标记：空心圆圈。勾上后圆圈消失，对勾从小到大出现。
function OptionCheckMark({ checked }: { checked: boolean }) {
  return (
    <span
      aria-hidden
      className={cn(
        OPTION_MARK_CLASS_NAME,
        // 圈用内描边画：和单选的圆一样大，不会因为多一圈边框而显得大一号。
        'ring-[1.5px] ring-inset',
        checked
          ? 'text-zinc-950 ring-transparent'
          : 'ring-zinc-300 group-hover:ring-zinc-400'
      )}
    >
      <Check
        className={cn(
          'size-4 transition-[opacity,scale] duration-150 ease-out motion-reduce:transition-none',
          checked ? 'scale-100 opacity-100' : 'scale-50 opacity-0'
        )}
        strokeWidth={2.5}
      />
    </span>
  )
}

// 多选题的选项。预设选项在前，用户自己写的回答排在后面：
// 自己写的始终是勾上的，再点一下就去掉。
function MultipleChoiceOptions({
  answers,
  onAnswer,
  options,
}: {
  answers: string[]
  onAnswer: (value: string) => void
  options: string[]
}) {
  const items = [
    ...options.map((option) => ({ value: option, selected: answers.includes(option) })),
    ...answers.filter((answer) => !options.includes(answer)).map((answer) => ({
      value: answer,
      selected: true,
    })),
  ]

  return items.map(({ selected, value }, itemIndex) => {
    // 相邻的几项都勾上时连成一整块：中间不留缝，只有这一段的两头是圆角。
    const joinsPrevious = selected && items[itemIndex - 1]?.selected === true
    const joinsNext = selected && items[itemIndex + 1]?.selected === true

    return (
      <button
        key={value}
        type="button"
        role="checkbox"
        aria-checked={selected}
        onClick={() => onAnswer(value)}
        className={cn(
          OPTION_ROW_CLASS_NAME,
          selected && OPTION_ROW_SELECTED_CLASS_NAME,
          joinsPrevious && OPTION_ROW_JOINT_CLASS_NAME,
          joinsNext && 'rounded-b-none'
        )}
      >
        <OptionCheckMark checked={selected} />
        <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{value}</span>
      </button>
    )
  })
}

// 问卷面板：贴在聊天输入框上方，一次只问一道题。
//
// 页眉左边是题干，右边是上一题、题号、下一题和收起。下面是选项，整行可点：
// - 单选：行首的圆里是字母，点一下就记下并翻到下一题；按对应的字母键也一样；
// - 多选：点一下勾上或去掉，勾了至少一项才能点右下角的「下一题」；
// - 页眉的前后箭头只管翻题，没答的题可以直接翻过去；
// - 最后一题不管单选多选都不会一点就交，右下角固定是「提交」，至少答了一道题就能点。
//
// 没有合适的选项时用户可以自己写一句：选项列表最后一行是「其他」，直接在这一行里写，
// 按回车填入，记成当前这道题的回答，显示成选项里的一行。正在写的字由外面持有
// （`customText`），填入时交给 `onCustomAnswer`。
// 写了还没填入的那句话也算数：点「下一题」会先把它填入，「提交」能不能点也把它算上
// （提交时由页面把它并进草稿）。
//
// 问卷展开时用不到聊天输入框，页面要把它收起来（对话布局的 inputHidden）。
// 面板自己不带底色，也不管升起和收起的动画：外面由对话布局（inputDock）用浅灰托盘
// 把它包起来，并负责它出现、消失时的动效。
//
// 交给后端的问卷（建课）：`requireAllAnswered` 时每道题都答了才能「提交」；
// `submitting` 时按钮变灰、写「提交中…」；`submitError` 是交卷失败时按钮左边的一句话。
export function ConversationQuestionnaireDock({
  customMaxLength,
  customText,
  draft,
  index,
  onAnswer,
  onCustomAnswer,
  onCustomTextChange,
  onIndexChange,
  onMinimize,
  onSubmit,
  questions,
  requireAllAnswered = false,
  submitError,
  submitting = false,
}: {
  // 「其他」那一行最多写多少字。
  customMaxLength?: number
  customText: string
  draft: QuestionnaireDraft
  index: number
  onAnswer: (value: string) => void
  onCustomAnswer: (text: string) => void
  onCustomTextChange: (text: string) => void
  onIndexChange: (index: number) => void
  onMinimize: () => void
  onSubmit: () => void
  questions: QuestionnaireQuestion[]
  requireAllAnswered?: boolean
  submitError?: string | null
  submitting?: boolean
}) {
  const titleId = useId()
  const rootRef = useRef<HTMLElement>(null)
  const optionsRef = useRef<HTMLDivElement>(null)
  const customInputRef = useRef<HTMLTextAreaElement>(null)

  const question = questions[index]
  const isLast = index === questions.length - 1
  const multiple = question.multiple === true
  const answers = getQuestionAnswers(draft, question)
  const customAnswers = getCustomAnswers(question, answers)
  // 写了还没填入的那句话。多选题里已经有同样的一条时不算（再填一次也不会多出一条）。
  const pendingAnswer = customText.trim()
  const hasPending =
    pendingAnswer !== '' && !(multiple && answers.includes(pendingAnswer))
  // 单选题在翻题之前不需要按钮；多选题和最后一题右下角有一个。
  const hasFooter = multiple || isLast
  // 每道题都有回答了：写了还没填入的那句话算这道题的回答。
  const allAnswered = questions.every(
    (item) =>
      getQuestionAnswers(draft, item).length > 0 || (item.id === question.id && hasPending)
  )
  const canSubmit = requireAllAnswered
    ? allAnswered
    : hasPending || countAnsweredQuestions(questions, draft) > 0
  const canProceed = isLast ? canSubmit && !submitting : hasPending || answers.length > 0

  // 把正在写的那句话填入：记成这道题的回答，「其他」那一行清空。
  const commitCustom = () => {
    if (pendingAnswer === '') {
      return
    }
    onCustomAnswer(pendingAnswer)
    onCustomTextChange('')
    // 单选题填完就算答完了，把焦点放下：字母快捷键重新可用，翻到下一题时焦点会接到选项区。
    // 多选题留在输入框里，可以接着写下一条。
    if (!multiple) {
      customInputRef.current?.blur()
    }
  }

  const handleProceed = () => {
    if (isLast) {
      onSubmit()
      return
    }
    commitCustom()
    onIndexChange(index + 1)
  }

  // 「其他」那一行里填入一条之后，上面多出一行，把输入的这一行留在看得见的地方。
  const customAnswerCount = customAnswers.length
  useEffect(() => {
    if (customAnswerCount > 0) {
      customInputRef.current?.scrollIntoView({ block: 'nearest' })
    }
  }, [customAnswerCount])

  // 换题之后，刚才点的那个选项或按钮已经随上一题消失，焦点会掉到页面上。
  // 把它接到新一题的选项区：键盘可以接着操作，读屏也会读到新的题干。
  const previousQuestionIdRef = useRef(question.id)
  useLayoutEffect(() => {
    if (previousQuestionIdRef.current === question.id) {
      return
    }
    previousQuestionIdRef.current = question.id
    if (document.activeElement === document.body) {
      optionsRef.current?.focus()
    }
  }, [question.id])

  // 单选题的字母是真的快捷键。只在焦点不在任何输入框里时生效，
  // 这样在「其他」那一行里打字不会被当成选了某个选项。
  // 「其他」那一行也占一个字母（排在预设选项后面），按下去是把光标放进去。
  useEffect(() => {
    if (multiple) {
      return undefined
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (
        event.repeat ||
        event.isComposing ||
        event.metaKey ||
        event.ctrlKey ||
        event.altKey
      ) {
        return
      }
      // 面板正在收起（外层被标成 inert）时，按键不再算数。
      if (rootRef.current?.closest('[inert]')) {
        return
      }
      const target = event.target
      const inQuestionnaire =
        target === document.body ||
        (target instanceof Node && rootRef.current?.contains(target))
      if (!inQuestionnaire) {
        return
      }
      // 「其他」那一行里打的字不算。
      if (target instanceof Element && target.closest('textarea, input')) {
        return
      }
      const letterIndex =
        event.key.length === 1 ? event.key.toUpperCase().charCodeAt(0) - 65 : -1
      const option = question.options[letterIndex]
      if (option !== undefined) {
        event.preventDefault()
        onAnswer(option)
      } else if (letterIndex === question.options.length) {
        // 拦下这次按键，不然这个字母会被打进刚拿到焦点的输入框里。
        event.preventDefault()
        customInputRef.current?.focus()
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [multiple, onAnswer, question.options])

  return (
    <section ref={rootRef} aria-label="问卷">
      {/* 下面没有聊天输入框，面板自己就是托盘里最下面的一块：
          底部留得少一点，最后一行到托盘下沿和到左右两边一样远（都是 12px）。 */}
      <div className="pt-3 pb-1.5">
        <header className="flex items-start gap-3 pr-2.5 pl-4">
          <h3
            id={titleId}
            aria-live="polite"
            className="min-w-0 flex-1 py-0.5 text-[15px] leading-6 font-medium text-zinc-950"
          >
            {question.title}
          </h3>
          <div className="flex shrink-0 items-center">
            <HeaderButton
              aria-label="上一题"
              disabled={index === 0}
              onClick={() => onIndexChange(index - 1)}
            >
              <ChevronLeft className="size-4" />
            </HeaderButton>
            <span className="min-w-9 text-center text-[13px] text-zinc-500 tabular-nums">
              {index + 1} / {questions.length}
            </span>
            <HeaderButton
              aria-label="下一题"
              disabled={isLast}
              onClick={() => onIndexChange(index + 1)}
            >
              <ChevronRight className="size-4" />
            </HeaderButton>
            <HeaderButton
              aria-label="收起问卷"
              title="收起问卷"
              className="ml-1"
              onClick={onMinimize}
            >
              <Minus className="size-4" />
            </HeaderButton>
          </div>
        </header>

        {/* 每道题的选项数不一样，换题、多出一条自己写的回答时高度平滑过渡。 */}
        <AnimatedHeight animateKey={`${question.id}:${customAnswers.length}`}>
          {/* 按题目 id 换一棵新的子树：上一题的选项和按钮整体卸载，新一题淡入。 */}
          <div key={question.id} className="animate-in duration-200 fade-in-0">
            <div
              ref={optionsRef}
              tabIndex={-1}
              role={multiple ? 'group' : 'radiogroup'}
              aria-labelledby={titleId}
              className="scrollbar-hidden flex max-h-[min(22rem,45vh)] flex-col gap-0.5 overflow-y-auto overscroll-contain px-1.5 pt-2 outline-none"
            >
              {multiple ? (
                <MultipleChoiceOptions
                  options={question.options}
                  answers={answers}
                  onAnswer={onAnswer}
                />
              ) : (
                <>
                  {question.options.map((option, optionIndex) => {
                    const selected = answers.includes(option)

                    return (
                      <button
                        key={option}
                        type="button"
                        role="radio"
                        aria-checked={selected}
                        aria-keyshortcuts={optionLetter(optionIndex)}
                        onClick={() => onAnswer(option)}
                        className={cn(
                          OPTION_ROW_CLASS_NAME,
                          selected && OPTION_ROW_SELECTED_CLASS_NAME
                        )}
                      >
                        <OptionLetterMark selected={selected}>
                          {optionLetter(optionIndex)}
                        </OptionLetterMark>
                        <span className="min-w-0 flex-1">{option}</span>
                      </button>
                    )
                  })}

                  {/* 用户自己写的回答排在预设选项后面，始终是选中的；选了别的选项它就消失。 */}
                  {customAnswers.map((answer) => (
                    <button
                      key={answer}
                      type="button"
                      role="radio"
                      aria-checked
                      onClick={() => onAnswer(answer)}
                      className={cn(OPTION_ROW_CLASS_NAME, OPTION_ROW_SELECTED_CLASS_NAME)}
                    >
                      <OptionLetterMark selected>
                        <PenLine className="size-3" />
                      </OptionLetterMark>
                      <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">
                        {answer}
                      </span>
                    </button>
                  ))}
                </>
              )}

              {/* 「其他」：排在所有选项（和已经填入的回答）后面，直接在这一行里写。 */}
              <QuestionnaireCustomRow
                textareaRef={customInputRef}
                maxLength={customMaxLength}
                text={customText}
                onTextChange={onCustomTextChange}
                onCommit={commitCustom}
                // 行首和这道题别的选项是同一种标记：单选是下一个字母，多选是空心圆圈。
                // 这一行本身不会被选中，所以单选的字母圆不带对勾。
                mark={
                  multiple ? (
                    <OptionCheckMark checked={false} />
                  ) : (
                    <span
                      aria-hidden
                      className={cn(
                        OPTION_MARK_CLASS_NAME,
                        LETTER_MARK_TEXT_CLASS_NAME,
                        LETTER_MARK_IDLE_CLASS_NAME
                      )}
                    >
                      {optionLetter(question.options.length)}
                    </span>
                  )
                }
              />
            </div>

            {hasFooter && (
              <div className="flex items-center justify-end gap-3 px-2.5 pt-2">
                {isLast && submitError ? (
                  <p role="alert" className="min-w-0 text-[13px] leading-5 text-destructive">
                    {submitError}
                  </p>
                ) : null}
                <button
                  type="button"
                  disabled={!canProceed}
                  onClick={handleProceed}
                  className="inline-flex h-[33px] shrink-0 items-center rounded-full bg-zinc-950 px-3.5 text-[14px] text-white outline-none transition-colors hover:bg-zinc-800 focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-2 focus-visible:ring-offset-zinc-100 disabled:bg-zinc-200 disabled:text-zinc-400"
                >
                  {isLast ? (submitting ? '提交中…' : '提交') : '下一题'}
                </button>
              </div>
            )}
          </div>
        </AnimatedHeight>
      </div>
    </section>
  )
}
