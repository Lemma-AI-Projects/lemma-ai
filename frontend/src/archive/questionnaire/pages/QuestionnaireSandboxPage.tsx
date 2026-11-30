import { useEffect, useMemo, useRef, useState } from 'react'
import { RotateCcw } from 'lucide-react'

import { SandboxVariantSwitch } from '@/components/SandboxVariantSwitch'
import { ConversationLayout } from '@/archive/questionnaire/features/conversation/ConversationLayout'
import { ConversationMessageList } from '@/archive/questionnaire/features/conversation/ConversationMessageList'
import { ConversationMoreMenu } from '@/archive/questionnaire/features/conversation/ConversationMoreMenu'
import { ConversationTurn } from '@/archive/questionnaire/features/conversation/ConversationTurn'
import {
  createConversationTurns,
  type ConversationSourceMessage,
} from '@/archive/questionnaire/features/conversation/createConversationTurns'
import { ConversationQuestionnaireCollapsed } from '@/archive/questionnaire/features/conversation/questionnaire/ConversationQuestionnaireCollapsed'
import { QuestionnaireComposerTag } from '@/archive/questionnaire/features/conversation/questionnaire/ConversationQuestionnaireCustomEntry'
import {
  ConversationQuestionnaireDock,
  type QuestionnaireMultipleStyle,
  type QuestionnaireSingleStyle,
  type QuestionnaireUnderlay,
} from '@/archive/questionnaire/features/conversation/questionnaire/ConversationQuestionnaireDock'
import { ConversationQuestionnaireReceipt } from '@/archive/questionnaire/features/conversation/questionnaire/ConversationQuestionnaireReceipt'
import {
  type QuestionnaireDraft,
  type QuestionnaireQuestion,
} from '@/archive/questionnaire/features/conversation/questionnaire/questionnaire'
import { useQuestionnaire } from '@/archive/questionnaire/features/conversation/questionnaire/useQuestionnaire'
import { useStickToBottom } from '@/archive/questionnaire/features/conversation/useStickToBottom'
import {
  questionnaireSandboxMessages,
  questionnaireSandboxReply,
  questionnaireSandboxSamples,
  type QuestionnaireSampleId,
} from '@/archive/questionnaire/mock/questionnaireSandbox'

const SAMPLE_OPTIONS: { value: QuestionnaireSampleId; label: string }[] = [
  { value: 'single-last', label: '末题单选' },
  { value: 'multi-last', label: '末题多选' },
]

// 待选的单选题样式：选中的那一项和多选题一个样子，还是之前的黑圆白底。
const SINGLE_STYLE_OPTIONS: { value: QuestionnaireSingleStyle; label: string }[] = [
  { value: 'matched', label: '和多选一致' },
  { value: 'classic', label: '黑圆白底（之前）' },
]

// 待选的多选题样式。
const MULTIPLE_STYLE_OPTIONS: { value: QuestionnaireMultipleStyle; label: string }[] = [
  { value: 'check', label: '只留对勾' },
  { value: 'trailing', label: '右侧对勾' },
  { value: 'chips', label: '胶囊' },
  { value: 'soft', label: '浅灰圆（之前）' },
]

// 待选的垫底：选中的选项垫什么底。单选题选「黑圆白底（之前）」时不跟着它走，始终是白底。
const UNDERLAY_OPTIONS: { value: QuestionnaireUnderlay; label: string }[] = [
  { value: 'white', label: '白（现在）' },
  { value: 'soft', label: '柔白' },
  { value: 'gray', label: '灰' },
  { value: 'bordered', label: '白加细边' },
]

// 相邻的几项都勾上时，垫底是各自一块还是连成一整块。「胶囊」不是一行一行的，不受影响。
type MergeOption = 'separate' | 'merged'

const MERGE_OPTIONS: { value: MergeOption; label: string }[] = [
  { value: 'separate', label: '分开' },
  { value: 'merged', label: '连成一片' },
]

// 待选的「自己写回答」的地方：没有合适的选项时，用户在哪里写一句自己的回答。
// - inline：选项列表最后多一行「其他」，直接在那一行里写；聊天输入框收起来；
// - bar：面板最下面一条回答栏；聊天输入框收起来；
// - dressed：还是在聊天输入框里写，但它换了装：加号换成一枚「其他回答」的标签，发送按钮换成「填入」；
// - composer：之前的做法，聊天输入框原样不动，只换了提示文字。
type CustomEntryOption = 'inline' | 'bar' | 'dressed' | 'composer'

const CUSTOM_ENTRY_OPTIONS: { value: CustomEntryOption; label: string }[] = [
  { value: 'inline', label: '「其他」选项' },
  { value: 'bar', label: '回答栏' },
  { value: 'dressed', label: '输入框换装' },
  { value: 'composer', label: '原输入框（之前）' },
]

// 问卷现在处在哪一步：
// - open：展开在输入框上方，自己写的文字记成当前这道题的回答（在哪里写见上面）；
// - minimized：收起成消息流里的一行，输入框恢复成普通聊天；
// - submitted：已经提交，消息流里多出一条回执。
type QuestionnairePhase = 'open' | 'minimized' | 'submitted'

// 问卷出现之后消息流里新增的内容：普通消息，或一条问卷回执。
type StreamEntry =
  | { id: string; kind: 'message'; message: ConversationSourceMessage }
  | { id: string; kind: 'receipt'; draft: QuestionnaireDraft }

// 一轮完整的演示：一段对话，末尾助手发来一份问卷。换示例或点「重新开始」时整个重来。
function QuestionnaireDemo({
  customEntry,
  mergeSelected,
  multipleStyle,
  underlay,
  questions,
  singleStyle,
}: {
  customEntry: CustomEntryOption
  mergeSelected: boolean
  multipleStyle: QuestionnaireMultipleStyle
  singleStyle: QuestionnaireSingleStyle
  underlay: QuestionnaireUnderlay
  questions: QuestionnaireQuestion[]
}) {
  // 自己写回答的地方在问卷面板里：问卷展开时聊天输入框用不上，收起来。
  const fieldInDock = customEntry === 'inline' || customEntry === 'bar'
  const [phase, setPhase] = useState<QuestionnairePhase>('open')
  const [inputText, setInputText] = useState('')
  const [entries, setEntries] = useState<StreamEntry[]>([])
  const questionnaire = useQuestionnaire(questions)
  const scrollRef = useRef<HTMLDivElement>(null)
  const followToBottom = useStickToBottom(scrollRef)
  const replyTimerRef = useRef<number | undefined>(undefined)

  useEffect(() => () => window.clearTimeout(replyTimerRef.current), [])

  const initialTurns = useMemo(
    () => createConversationTurns('questionnaire-sandbox', questionnaireSandboxMessages),
    []
  )
  const entryTurns = useMemo(
    () =>
      entries.map((entry) => ({
        entry,
        turn:
          entry.kind === 'message'
            ? createConversationTurns(entry.id, [entry.message])[0]
            : null,
      })),
    [entries]
  )

  const appendMessage = (role: 'user' | 'assistant', message: string) => {
    followToBottom()
    setEntries((current) => [
      ...current,
      {
        id: crypto.randomUUID(),
        kind: 'message',
        message: { role, message, date: new Date().toISOString() },
      },
    ])
  }

  const handleSend = (text: string) => {
    // 问卷展开时，输入框里发来的文字就是当前这道题的回答；其余时候是普通聊天。
    if (phase === 'open') {
      questionnaire.answer(text)
    } else {
      appendMessage('user', text)
    }
  }

  const handleSubmit = () => {
    followToBottom()
    setPhase('submitted')
    // 新的几种做法里，写了还没填入的那句话提交时也算数；之前的做法不变。
    const draft =
      customEntry === 'composer' ? questionnaire.draft : questionnaire.draftWithPending()
    setEntries((current) => [
      ...current,
      { id: crypto.randomUUID(), kind: 'receipt', draft },
    ])
    // 没有后端，隔一小会儿补一句固定的回应，演示回执之后对话照常继续。
    replyTimerRef.current = window.setTimeout(
      () => appendMessage('assistant', questionnaireSandboxReply),
      700
    )
  }

  return (
    <ConversationLayout
      scrollRef={scrollRef}
      input={
        phase === 'open' && customEntry === 'dressed'
          ? {
              // 换了装的输入框：写的是当前这道题还没填入的那句话，「填入」记成回答。
              value: questionnaire.pendingText,
              onValueChange: questionnaire.setPendingText,
              isStreaming: false,
              onSend: questionnaire.write,
              onStop: () => undefined,
              placeholder: '没有合适的选项？在这里写下你的回答',
              toolbarStart: <QuestionnaireComposerTag />,
              sendLabel: '填入',
            }
          : {
              value: inputText,
              onValueChange: setInputText,
              isStreaming: false,
              onSend: handleSend,
              onStop: () => undefined,
              placeholder:
                phase === 'open' ? '没有合适的选项？在这里写下你的回答' : undefined,
            }
      }
      inputHidden={phase === 'open' && fieldInDock}
      inputDock={
        phase === 'open' ? (
          <ConversationQuestionnaireDock
            questions={questions}
            customEntry={fieldInDock ? customEntry : 'composer'}
            customText={customEntry === 'composer' ? undefined : questionnaire.pendingText}
            onCustomTextChange={
              customEntry === 'composer' ? undefined : questionnaire.setPendingText
            }
            onCustomAnswer={customEntry === 'composer' ? undefined : questionnaire.write}
            singleStyle={singleStyle}
            multipleStyle={multipleStyle}
            underlay={underlay}
            mergeSelected={mergeSelected}
            index={questionnaire.index}
            draft={questionnaire.draft}
            onIndexChange={questionnaire.goTo}
            onAnswer={questionnaire.answer}
            onMinimize={() => {
              followToBottom()
              setPhase('minimized')
            }}
            onSubmit={handleSubmit}
          />
        ) : null
      }
      moreMenu={<ConversationMoreMenu projects={[]} onDeleted={() => undefined} />}
    >
      <div className="flex flex-col gap-8 py-6">
        <ConversationMessageList turns={initialTurns} className="py-0" />
        {/* 收起的问卷那一行的位置，一直留着：空的时候用负边距抵掉列表的行距，不占地方。
            这一行出现时连同它上面 16px 的间距一起从 0 长出来，消息不会先跳一下。
            间距比别的消息小，贴近助手发问卷的那条：它是那条消息带出来的，不是新的一轮。 */}
        <div className="-mt-8">
          {phase === 'minimized' && (
            <ConversationQuestionnaireCollapsed
              className="pt-4"
              questions={questions}
              index={questionnaire.index}
              draft={questionnaire.draft}
              onRestore={() => {
                followToBottom()
                setPhase('open')
              }}
            />
          )}
        </div>
        {entryTurns.map(({ entry, turn }) =>
          entry.kind === 'receipt' ? (
            <ConversationQuestionnaireReceipt
              key={entry.id}
              questions={questions}
              draft={entry.draft}
            />
          ) : (
            turn && <ConversationTurn key={entry.id} turn={turn} />
          )
        )}
      </div>
    </ConversationLayout>
  )
}

// [sandbox] 问卷调试页：一段示例对话，末尾助手发来一份问卷，用来看新的问卷交互。
// 问卷贴在输入框上方、一次一题，作答、收起、提交都在对话里完成。不发任何请求。
export function QuestionnaireSandboxPage() {
  const [sample, setSample] = useState<QuestionnaireSampleId>('single-last')
  const [multipleStyle, setMultipleStyle] = useState<QuestionnaireMultipleStyle>('check')
  const [singleStyle, setSingleStyle] = useState<QuestionnaireSingleStyle>('matched')
  const [underlay, setUnderlay] = useState<QuestionnaireUnderlay>('gray')
  const [merge, setMerge] = useState<MergeOption>('merged')
  const [customEntry, setCustomEntry] = useState<CustomEntryOption>('inline')
  // 每点一次「重新开始」加一，用来让演示整个重来。
  const [round, setRound] = useState(0)

  return (
    <div className="flex h-full flex-col gap-2">
      <div className="flex shrink-0 flex-wrap items-center gap-x-4 gap-y-2 rounded-md border border-zinc-200/80 bg-zinc-50 px-3 py-2">
        <span className="text-xs font-medium text-zinc-400">问卷调试</span>
        <SandboxVariantSwitch
          label="示例问卷"
          options={SAMPLE_OPTIONS}
          value={sample}
          onValueChange={setSample}
        />
        <SandboxVariantSwitch
          label="单选样式"
          options={SINGLE_STYLE_OPTIONS}
          value={singleStyle}
          onValueChange={setSingleStyle}
        />
        <SandboxVariantSwitch
          label="多选样式"
          options={MULTIPLE_STYLE_OPTIONS}
          value={multipleStyle}
          onValueChange={setMultipleStyle}
        />
        <SandboxVariantSwitch
          label="垫底"
          options={UNDERLAY_OPTIONS}
          value={underlay}
          onValueChange={setUnderlay}
        />
        <SandboxVariantSwitch
          label="相邻勾选"
          options={MERGE_OPTIONS}
          value={merge}
          onValueChange={setMerge}
        />
        <SandboxVariantSwitch
          label="自己写回答"
          options={CUSTOM_ENTRY_OPTIONS}
          value={customEntry}
          onValueChange={setCustomEntry}
        />
        <button
          type="button"
          onClick={() => setRound((current) => current + 1)}
          className="ml-auto inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs text-zinc-500 transition-colors hover:bg-zinc-200/60 hover:text-zinc-800"
        >
          <RotateCcw className="size-3" />
          重新开始
        </button>
      </div>
      <div className="min-h-0 flex-1">
        <QuestionnaireDemo
          key={`${sample}:${round}`}
          questions={questionnaireSandboxSamples[sample]}
          singleStyle={singleStyle}
          multipleStyle={multipleStyle}
          underlay={underlay}
          mergeSelected={merge === 'merged'}
          customEntry={customEntry}
        />
      </div>
    </div>
  )
}
