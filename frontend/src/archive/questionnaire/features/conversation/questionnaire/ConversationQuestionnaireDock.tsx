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
  QuestionnaireCustomBar,
  QuestionnaireCustomRow,
} from './ConversationQuestionnaireCustomEntry'
import {
  countAnsweredQuestions,
  getCustomAnswers,
  getQuestionAnswers,
  type QuestionnaireDraft,
  type QuestionnaireQuestion,
} from './questionnaire'

// 选项行：整行可点。面板垫在浅灰托盘上，选中的行垫一层底色。
const OPTION_ROW_CLASS_NAME =
  'group flex w-full items-start gap-2.5 rounded-lg px-2.5 py-[7px] text-left text-[14.5px] leading-[22px] text-zinc-900 outline-none transition-colors hover:bg-black/[0.045] focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-inset'
// 单选「之前」那一种的选中行：白片。
const OPTION_ROW_SELECTED_CLASS_NAME = 'bg-white hover:bg-white'

// 选项行首的圆形标记，单选、多选同一个大小：
// - 单选是一枚浅灰的圆，里面是快捷键字母（自己写的回答放一支笔）；选中之后的样子见下面的 QuestionnaireSingleStyle；
// - 多选是一个空心圆圈，勾上之后的样子见下面的 QuestionnaireMultipleStyle。
const OPTION_MARK_CLASS_NAME =
  'mt-px inline-flex size-5 shrink-0 items-center justify-center rounded-full transition-[background-color,color,box-shadow] duration-150'

// 单选题选中的那一项长什么样（候选，供 Sandbox 对比）：
// - matched：和多选题「只留对勾」一致。行首的字母圆让位给一个对勾，不带圆、不带底色；
//   垫的底色和多选题用同一种（`underlay`）。两种题选中之后是同一个样子；
// - classic：之前的做法。字母圆变成实心深色圆、字母变白，行垫白底，不跟 `underlay` 走。
export type QuestionnaireSingleStyle = 'matched' | 'classic'

// 多选题的选项长什么样（候选，供 Sandbox 对比）。勾上的选项都垫底。
// 多选会同时勾上好几项，「整行变白」之外行首再放一个带底色的标记，是两层东西在说同一件事，
// 所以这几种的思路都是让「勾上」只剩一层：
// - soft：行首的圆圈勾上后变成浅灰圆加深色对勾（之前选定的配色，留作对照）；
// - check：行首的圆圈勾上后整个让位给一个对勾，不带圆、不带底色；
// - trailing：行首什么都不放，勾上的行在最右边出现对勾，和输入框加号面板里附资料是同一种做法；
// - chips：不排成一行一行，选项是一枚枚描边的胶囊，勾上的变成白色实心，没有对勾。
export type QuestionnaireMultipleStyle = 'soft' | 'check' | 'trailing' | 'chips'

// 选中的选项垫什么底（候选，供 Sandbox 对比）。多选题都跟着它走；单选题只有 matched 那一种跟着走。
// 托盘是 zinc-100，下面的输入框是白底加一圈 zinc-200 的细边：
// - white：纯白（现在的做法），和输入框一样亮；
// - soft：半透明的白，比托盘亮一点，但不到输入框那么亮；
// - gray：反过来，比托盘深一点的灰，像是按下去了；
// - bordered：白底加一圈细边，和输入框同一种做法。
export type QuestionnaireUnderlay = 'white' | 'soft' | 'gray' | 'bordered'

// 每种垫底对应的类名：
// - row：勾上的那一行；
// - joint：相邻两行都勾上、要连成一整块时，填在两行之间那 2px 缝里的一条（画在后一行的 ::before 上）；
// - chip：「胶囊」样式里勾上的那一枚。
const UNDERLAY_CLASS_NAMES: Record<
  QuestionnaireUnderlay,
  { chip: string; joint: string; row: string }
> = {
  white: {
    row: 'bg-white hover:bg-white',
    joint: 'before:-top-0.5 before:h-0.5 before:bg-white',
    chip: 'border-transparent bg-white',
  },
  soft: {
    row: 'bg-white/55 hover:bg-white/55',
    joint: 'before:-top-0.5 before:h-0.5 before:bg-white/55',
    chip: 'border-transparent bg-white/55',
  },
  gray: {
    row: 'bg-black/[0.07] hover:bg-black/[0.07]',
    joint: 'before:-top-0.5 before:h-0.5 before:bg-black/[0.07]',
    chip: 'border-transparent bg-black/[0.07]',
  },
  bordered: {
    row: 'bg-white ring-1 ring-zinc-200 ring-inset hover:bg-white',
    // 细边画在行内侧，所以这一条要上下各多盖 1px，把两行相接处的横线盖掉，再把左右两条竖线接上。
    joint:
      'before:-top-[3px] before:h-1 before:bg-white before:shadow-[inset_1px_0_0_var(--color-zinc-200),inset_-1px_0_0_var(--color-zinc-200)]',
    chip: 'border-zinc-200 bg-white',
  },
}

// 没有合适的选项时，用户在哪里自己写一句回答（候选，供 Sandbox 对比）：
// - composer：面板里不放输入的地方，在下面的聊天输入框里写；
// - inline：选项列表最后多一行「其他」，直接在这一行里写；
// - bar：面板最下面一条回答栏，和「下一题」「提交」排在同一行。
// 后两种用不到聊天输入框，页面要把它收起来（对话布局的 inputHidden）。
export type QuestionnaireCustomEntry = 'composer' | 'inline' | 'bar'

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
// `checkWhenSelected`：选中后圆和字母都消失，原位只剩一个对勾（和多选题「只留对勾」同一个对勾）；
// 否则选中后是实心深色圆、字母变白。
function OptionLetterMark({
  checkWhenSelected,
  children,
  selected,
}: {
  checkWhenSelected: boolean
  children: ReactNode
  selected: boolean
}) {
  if (!checkWhenSelected) {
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

  return (
    <span
      aria-hidden
      className={cn(
        OPTION_MARK_CLASS_NAME,
        'relative text-[11px] leading-none font-medium',
        selected ? 'text-zinc-950' : 'bg-zinc-200/80 text-zinc-600'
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
  underlay,
  variant,
}: {
  answers: string[]
  mergeSelected: boolean
  onAnswer: (value: string) => void
  options: string[]
  underlay: QuestionnaireUnderlay
  variant: QuestionnaireMultipleStyle
}) {
  const underlayClassNames = UNDERLAY_CLASS_NAMES[underlay]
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
            ? cn(underlayClassNames.chip, 'text-zinc-950')
            : 'border-zinc-300/80 text-zinc-700 hover:bg-black/[0.045] hover:text-zinc-950'
        )}
      >
        {value}
      </button>
    ))
  }

  return items.map(({ selected, value }, itemIndex) => {
    // 相邻的几项都勾上时可以连成一整块：中间不留缝，只有这一段的两头是圆角。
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
          selected && underlayClassNames.row,
          // 行与行之间那 2px 的缝用同一种底色填上，而不是把行挪到一起：勾上、去掉时别的行不会跟着动。
          joinsPrevious &&
            cn(
              'relative rounded-t-none before:absolute before:inset-x-0',
              underlayClassNames.joint
            ),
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
//   选中的那一项长什么样由 `singleStyle` 决定；
// - 多选：点一下勾上或去掉，勾了至少一项才能点右下角的「下一题」；选项长什么样由
//   `multipleStyle` 决定，`mergeSelected` 决定相邻的几项都勾上时要不要连成一整块；
// - 选中的选项垫什么底由 `underlay` 决定；
// - 页眉的前后箭头只管翻题，没答的题可以直接翻过去；
// - 最后一题不管单选多选都不会一点就交，右下角固定是「提交」，至少答了一道题就能点。
//
// 没有合适的选项时用户可以自己写一句，记成当前这道题的回答，显示成选项里的一行。
// 在哪里写由 `customEntry` 决定（见 QuestionnaireCustomEntry）。正在写的字由外面持有
// （`customText`），填入时交给 `onCustomAnswer`；这三个都不传就是之前的做法：
// 面板完全不管，由页面把聊天输入框里发来的文字记成回答。
// 传了 `customText` 之后，写了还没填入的那句话也算数：点「下一题」会先把它填入，
// 「提交」能不能点也把它算上（提交时由页面把它并进草稿）。
//
// 面板自己不带底色，也不管升起和收起的动画：外面由对话布局（inputDock）用浅灰托盘
// 把它和输入框包在一起，并负责它出现、消失时的动效。
export function ConversationQuestionnaireDock({
  customEntry = 'composer',
  customText,
  draft,
  index,
  onAnswer,
  onCustomAnswer,
  onCustomTextChange,
  onIndexChange,
  onMinimize,
  mergeSelected = true,
  multipleStyle = 'check',
  onSubmit,
  questions,
  singleStyle = 'matched',
  underlay = 'gray',
}: {
  customEntry?: QuestionnaireCustomEntry
  customText?: string
  draft: QuestionnaireDraft
  index: number
  mergeSelected?: boolean
  multipleStyle?: QuestionnaireMultipleStyle
  onAnswer: (value: string) => void
  onCustomAnswer?: (text: string) => void
  onCustomTextChange?: (text: string) => void
  onIndexChange: (index: number) => void
  onMinimize: () => void
  onSubmit: () => void
  questions: QuestionnaireQuestion[]
  singleStyle?: QuestionnaireSingleStyle
  underlay?: QuestionnaireUnderlay
}) {
  const singleMatched = singleStyle === 'matched'
  const singleSelectedClassName = singleMatched
    ? UNDERLAY_CLASS_NAMES[underlay].row
    : OPTION_ROW_SELECTED_CLASS_NAME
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
  const pendingAnswer = (customText ?? '').trim()
  const hasPending =
    pendingAnswer !== '' && !(multiple && answers.includes(pendingAnswer))
  // 单选题在翻题之前不需要按钮；多选题和最后一题右下角有一个。
  const hasFooter = multiple || isLast
  const canProceed =
    hasPending ||
    (isLast ? countAnsweredQuestions(questions, draft) > 0 : answers.length > 0)

  // 把正在写的那句话填入：记成这道题的回答，输入的地方清空。
  const commitCustom = () => {
    if (pendingAnswer === '') {
      return
    }
    onCustomAnswer?.(pendingAnswer)
    onCustomTextChange?.('')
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
    if (customEntry === 'inline' && customAnswerCount > 0) {
      customInputRef.current?.scrollIntoView({ block: 'nearest' })
    }
  }, [customAnswerCount, customEntry])

  const footerButton = hasFooter && (
    <button
      type="button"
      disabled={!canProceed}
      onClick={handleProceed}
      className={cn(
        'inline-flex h-[33px] shrink-0 items-center rounded-full bg-zinc-950 px-3.5 text-[14px] text-white outline-none transition-colors hover:bg-zinc-800 focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-2 focus-visible:ring-offset-zinc-100 disabled:bg-zinc-200 disabled:text-zinc-400',
        // 和回答栏排在同一行时，两个一样高。
        customEntry === 'bar' && 'h-9'
      )}
    >
      {isLast ? '提交' : '下一题'}
    </button>
  )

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
  // 这样在聊天框或「其他」那一行里打字不会被当成选了某个选项。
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
      // 面板里自己的输入框（「其他」那一行、回答栏）里打的字也不算。
      if (target instanceof Element && target.closest('textarea, input')) {
        return
      }
      const letterIndex =
        event.key.length === 1 ? event.key.toUpperCase().charCodeAt(0) - 65 : -1
      const option = question.options[letterIndex]
      if (option !== undefined) {
        event.preventDefault()
        onAnswer(option)
      } else if (customEntry === 'inline' && letterIndex === question.options.length) {
        // 拦下这次按键，不然这个字母会被打进刚拿到焦点的输入框里。
        event.preventDefault()
        customInputRef.current?.focus()
      }
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [customEntry, multiple, onAnswer, question.options])

  return (
    <section ref={rootRef} aria-label="问卷">
      {/* 输入的地方在面板里时，下面没有聊天输入框，面板自己就是托盘里最下面的一块：
          底部留得少一点，最后一行到托盘下沿和到左右两边一样远（都是 12px）。 */}
      <div className={cn('pt-3', customEntry === 'composer' ? 'pb-2.5' : 'pb-1.5')}>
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
                  underlay={underlay}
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
                          selected && singleSelectedClassName
                        )}
                      >
                        <OptionLetterMark
                          selected={selected}
                          checkWhenSelected={singleMatched}
                        >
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
                      className={cn(OPTION_ROW_CLASS_NAME, singleSelectedClassName)}
                    >
                      <OptionLetterMark selected checkWhenSelected={singleMatched}>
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
              {customEntry === 'inline' && (
                <QuestionnaireCustomRow
                  textareaRef={customInputRef}
                  text={customText ?? ''}
                  onTextChange={(text) => onCustomTextChange?.(text)}
                  onCommit={commitCustom}
                  // 行首和这道题别的选项是同一种标记：单选是下一个字母，多选是空心圆圈。
                  // 多选题的选项行首本来就不放标记的那两种样式，这一行也不放。
                  mark={
                    !multiple ? (
                      <OptionLetterMark selected={false} checkWhenSelected={false}>
                        {optionLetter(question.options.length)}
                      </OptionLetterMark>
                    ) : multipleStyle === 'check' || multipleStyle === 'soft' ? (
                      <OptionCheckMark checked={false} bare={multipleStyle === 'check'} />
                    ) : null
                  }
                  className={
                    multiple && multipleStyle === 'chips' ? 'basis-full' : undefined
                  }
                />
              )}
            </div>

            {footerButton && customEntry !== 'bar' && (
              <div className="flex justify-end px-2.5 pt-2">{footerButton}</div>
            )}
          </div>
        </AnimatedHeight>

        {/* 回答栏：固定在面板最下面，换题时不跟着选项一起换；「下一题」「提交」和它排在同一行。 */}
        {customEntry === 'bar' && (
          <div className="flex items-end gap-2 px-1.5 pt-2">
            <QuestionnaireCustomBar
              besidePrimary={hasFooter}
              textareaRef={customInputRef}
              text={customText ?? ''}
              onTextChange={(text) => onCustomTextChange?.(text)}
              onCommit={commitCustom}
            />
            {footerButton}
          </div>
        )}
      </div>
    </section>
  )
}
