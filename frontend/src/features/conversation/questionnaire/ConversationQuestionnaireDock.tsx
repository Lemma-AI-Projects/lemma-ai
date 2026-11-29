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
import {
  countAnsweredQuestions,
  getCustomAnswers,
  getQuestionAnswers,
  type QuestionnaireDraft,
  type QuestionnaireQuestion,
} from './questionnaire'

// 选项行：整行可点。面板垫在浅灰托盘上，选中的行是白片（和输入框菜单里选中的资料同一种做法）。
const OPTION_ROW_CLASS_NAME =
  'group flex w-full items-start gap-2.5 rounded-lg px-2.5 py-[7px] text-left text-[14.5px] leading-[22px] text-zinc-900 outline-none transition-colors hover:bg-black/[0.045] focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-inset'
const OPTION_ROW_SELECTED_CLASS_NAME = 'bg-white hover:bg-white'

// 选项行首的圆形标记，单选、多选同一个大小：
// - 单选是一枚浅灰的圆，里面是快捷键字母（自己写的回答放一支笔）；选中后变成实心深色圆、字母变白；
// - 多选是一个空心圆圈，勾上之后的样子见下面的 QuestionnaireMultipleStyle。
const OPTION_MARK_CLASS_NAME =
  'mt-px inline-flex size-5 shrink-0 items-center justify-center rounded-full transition-[background-color,color,box-shadow] duration-150'

// 多选题的选项长什么样（候选，供 Sandbox 对比）。单选题不受影响；勾上的选项都垫白底。
// 多选会同时勾上好几项，「整行变白」之外行首再放一个带底色的标记，是两层东西在说同一件事，
// 所以这几种的思路都是让「勾上」只剩一层：
// - soft：行首的圆圈勾上后变成浅灰圆加深色对勾（之前选定的配色，留作对照）；
// - check：行首的圆圈勾上后整个让位给一个对勾，不带圆、不带底色；
// - trailing：行首什么都不放，勾上的行在最右边出现对勾，和输入框加号面板里附资料是同一种做法；
// - chips：不排成一行一行，选项是一枚枚描边的胶囊，勾上的变成白色实心，没有对勾。
export type QuestionnaireMultipleStyle = 'soft' | 'check' | 'trailing' | 'chips'

// 这几种样式在没勾之前看不出可以多选（行首没有圆圈），题干后面要注明。
const MULTIPLE_STYLES_NEEDING_HINT: QuestionnaireMultipleStyle[] = ['trailing', 'chips']

// 多选题里的一枚胶囊。
const OPTION_CHIP_CLASS_NAME =
  'inline-flex min-h-8 max-w-full items-center rounded-2xl border px-3 py-1 text-left text-[14.5px] leading-[22px] outline-none transition-colors [overflow-wrap:anywhere] focus-visible:ring-2 focus-visible:ring-zinc-300'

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

// 单选选项行首的标记：字母，或者别的小图标。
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
        'text-[11px] leading-none font-medium',
        selected ? 'bg-zinc-900 text-white' : 'bg-zinc-200/80 text-zinc-600'
      )}
    >
      {children}
    </span>
  )
}

// 多选选项行首的标记：空心圆圈，勾上后对勾从小到大出现。
// `bare`：勾上后圆圈消失，只剩一个对勾；否则是浅灰圆里一个小一号的对勾。
function OptionCheckMark({ bare, checked }: { bare: boolean; checked: boolean }) {
  return (
    <span
      aria-hidden
      className={cn(
        OPTION_MARK_CLASS_NAME,
        // 圈用内描边画：和单选的圆一样大，不会因为多一圈边框而显得大一号。
        'ring-[1.5px] ring-inset',
        checked
          ? cn('text-zinc-950 ring-transparent', !bare && 'bg-zinc-200')
          : 'ring-zinc-300 group-hover:ring-zinc-400'
      )}
    >
      <Check
        className={cn(
          'transition-[opacity,scale] duration-150 ease-out motion-reduce:transition-none',
          bare ? 'size-4' : 'size-3',
          checked ? 'scale-100 opacity-100' : 'scale-50 opacity-0'
        )}
        strokeWidth={bare ? 2.5 : 3}
      />
    </span>
  )
}

// 多选题的选项。预设选项在前，用户自己写的回答排在后面：
// 自己写的始终是勾上的，再点一下就去掉。
function MultipleChoiceOptions({
  answers,
  mergeSelected,
  onAnswer,
  options,
  variant,
}: {
  answers: string[]
  mergeSelected: boolean
  onAnswer: (value: string) => void
  options: string[]
  variant: QuestionnaireMultipleStyle
}) {
  const items = [
    ...options.map((option) => ({ value: option, selected: answers.includes(option) })),
    ...answers.filter((answer) => !options.includes(answer)).map((answer) => ({
      value: answer,
      selected: true,
    })),
  ]

  if (variant === 'chips') {
    return items.map(({ selected, value }) => (
      <button
        key={value}
        type="button"
        role="checkbox"
        aria-checked={selected}
        onClick={() => onAnswer(value)}
        className={cn(
          OPTION_CHIP_CLASS_NAME,
          selected
            ? 'border-transparent bg-white text-zinc-950'
            : 'border-zinc-300/80 text-zinc-700 hover:bg-black/[0.045] hover:text-zinc-950'
        )}
      >
        {value}
      </button>
    ))
  }

  return items.map(({ selected, value }, itemIndex) => {
    // 相邻的几项都勾上时可以连成一整块白底：中间不留缝，只有这一段的两头是圆角。
    const joinsPrevious =
      mergeSelected && selected && items[itemIndex - 1]?.selected === true
    const joinsNext = mergeSelected && selected && items[itemIndex + 1]?.selected === true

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
          // 行与行之间那 2px 的缝用白色填上，而不是把行挪到一起：勾上、去掉时别的行不会跟着动。
          joinsPrevious &&
            'relative rounded-t-none before:absolute before:inset-x-0 before:-top-0.5 before:h-0.5 before:bg-white',
          joinsNext && 'rounded-b-none'
        )}
      >
        {variant !== 'trailing' && (
          <OptionCheckMark checked={selected} bare={variant === 'check'} />
        )}
        <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{value}</span>
        {variant === 'trailing' && (
          <Check
            aria-hidden
            className={cn(
              'mt-[3px] size-4 shrink-0 text-zinc-950 transition-[opacity,scale] duration-150 ease-out motion-reduce:transition-none',
              selected ? 'scale-100 opacity-100' : 'scale-50 opacity-0'
            )}
          />
        )}
      </button>
    )
  })
}

// 问卷面板：贴在聊天输入框上方，一次只问一道题。
//
// 页眉左边是题干，右边是上一题、题号、下一题和收起。下面是选项，整行可点：
// - 单选：行首的圆里是字母，点一下就记下并翻到下一题；按对应的字母键也一样；
// - 多选：点一下勾上或去掉，勾了至少一项才能点右下角的「下一题」；选项长什么样由
//   `multipleStyle` 决定，`mergeSelected` 决定相邻的几项都勾上时要不要连成一整块；
// - 页眉的前后箭头只管翻题，没答的题可以直接翻过去；
// - 最后一题不管单选多选都不会一点就交，右下角固定是「提交」，至少答了一道题就能点。
// 用户在下面的聊天输入框里发来的文字会记成当前这道题的回答，显示成选项里的一行
// （那部分在页面里接线，这里只负责把它画出来）。
//
// 面板自己不带底色，也不管升起和收起的动画：外面由对话布局（inputDock）用浅灰托盘
// 把它和输入框包在一起，并负责它出现、消失时的动效。
export function ConversationQuestionnaireDock({
  draft,
  index,
  onAnswer,
  onIndexChange,
  onMinimize,
  mergeSelected = false,
  multipleStyle = 'soft',
  onSubmit,
  questions,
}: {
  draft: QuestionnaireDraft
  index: number
  mergeSelected?: boolean
  multipleStyle?: QuestionnaireMultipleStyle
  onAnswer: (value: string) => void
  onIndexChange: (index: number) => void
  onMinimize: () => void
  onSubmit: () => void
  questions: QuestionnaireQuestion[]
}) {
  const titleId = useId()
  const rootRef = useRef<HTMLElement>(null)
  const optionsRef = useRef<HTMLDivElement>(null)

  const question = questions[index]
  const isLast = index === questions.length - 1
  const multiple = question.multiple === true
  const answers = getQuestionAnswers(draft, question)
  const customAnswers = getCustomAnswers(question, answers)
  // 单选题在翻题之前不需要按钮；多选题和最后一题右下角有一个。
  const hasFooter = multiple || isLast
  const canProceed = isLast
    ? countAnsweredQuestions(questions, draft) > 0
    : answers.length > 0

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
  // 这样在下面的聊天框里打字不会被当成选了某个选项。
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
      const option =
        event.key.length === 1
          ? question.options[event.key.toUpperCase().charCodeAt(0) - 65]
          : undefined
      if (option !== undefined) {
        event.preventDefault()
        onAnswer(option)
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [multiple, onAnswer, question.options])

  return (
    <section ref={rootRef} aria-label="问卷">
      <div className="pt-3 pb-2.5">
        <header className="flex items-start gap-3 pr-2.5 pl-4">
          <h3
            id={titleId}
            aria-live="polite"
            className="min-w-0 flex-1 py-0.5 text-[15px] leading-6 font-medium text-zinc-950"
          >
            {question.title}
            {multiple && MULTIPLE_STYLES_NEEDING_HINT.includes(multipleStyle) && (
              <span className="font-normal text-zinc-500">（可多选）</span>
            )}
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
              className={cn(
                'scrollbar-hidden flex max-h-[min(22rem,45vh)] overflow-y-auto overscroll-contain outline-none',
                multiple && multipleStyle === 'chips'
                  ? // 胶囊左边和题干对齐。
                    'flex-wrap gap-1.5 px-4 pt-2.5 pb-0.5'
                  : 'flex-col gap-0.5 px-1.5 pt-2'
              )}
            >
              {multiple ? (
                <MultipleChoiceOptions
                  variant={multipleStyle}
                  mergeSelected={mergeSelected}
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
            </div>

            {hasFooter && (
              <div className="flex justify-end px-2.5 pt-2">
                <button
                  type="button"
                  disabled={!canProceed}
                  onClick={isLast ? onSubmit : () => onIndexChange(index + 1)}
                  className="inline-flex h-[33px] items-center rounded-full bg-zinc-950 px-3.5 text-[14px] text-white outline-none transition-colors hover:bg-zinc-800 focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-2 focus-visible:ring-offset-zinc-100 disabled:bg-zinc-200 disabled:text-zinc-400"
                >
                  {isLast ? '提交' : '下一题'}
                </button>
              </div>
            )}
          </div>
        </AnimatedHeight>
      </div>
    </section>
  )
}
