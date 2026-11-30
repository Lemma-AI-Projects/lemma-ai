import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useQueryClient } from '@tanstack/react-query'

import { Button } from '@/components/ui/button'
import {
  ConversationLayout,
  ConversationMessageList,
  ConversationQuestionnaireCollapsed,
  ConversationQuestionnaireDock,
  ConversationQuestionnaireReceipt,
  createConversationTurns,
  useStickToBottom,
} from '@/features/conversation'
import {
  DeleteCourseDialog,
  coursesListQueryKey,
  useDeleteCourseMutation,
} from '@/features/course'
import { isNotFoundError } from '@/lib/apiUtils'
import { BuildCards } from './BuildCards'
import { BuildFailureRow } from './BuildFailureRow'
import { BuildMoreMenu } from './BuildMoreMenu'
import { BuildStatusRow } from './BuildStatusRow'
import { toQuestionnaire } from './buildQuestionnaire'
import { buildStreamItems, type BuildStreamItem } from './buildStream'
import { BUILD_PAGE_TEXT, BUILD_STATUS_TEXT, describeStartError } from './buildTexts'
import {
  ANSWER_MAX_LENGTH,
  useCourseBuildQuery,
  useRetryBuildMutation,
  useStartCourseMutation,
  useStartCourseState,
  type BuildRound,
  type CourseBuild,
} from './courseBuildApi'
import { toStartCourseRequest, type CourseBuildStartInput } from './courseBuildRequest'
import { useBuildQuestionnaire } from './useBuildQuestionnaire'

// 模块级防重：StrictMode 双挂载与重渲染下，同一次发送只交给后端一次。
// 刷新页面后它清空了，会带同一个 requestId 再发一次，后端回的还是同一门课。
const sentStartRequests = new Set<string>()

const NO_INPUT = {
  value: '',
  onValueChange: () => undefined,
  isStreaming: false,
  onSend: () => undefined,
  onStop: () => undefined,
}

function CenteredNotice({ children }: { children: ReactNode }) {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 py-10">{children}</div>
  )
}

function RequestBubble({ id, text }: { id: string; text: string }) {
  const turns = useMemo(
    () => createConversationTurns(id, [{ role: 'user', message: text, date: '' }]),
    [id, text]
  )
  return <ConversationMessageList turns={turns} className="py-0" />
}

function SubmittedRound({ round }: { round: BuildRound }) {
  const { questions, draft } = useMemo(() => toQuestionnaire(round), [round])
  return <ConversationQuestionnaireReceipt questions={questions} draft={draft} />
}

/**
 * 建课页：从首页说的一句话到一门排进日程的课。长得像一段对话（同一个外壳、同样的气泡
 * 和问卷），但不是对话：底部的聊天输入框一直收着，消息流完全由建课状态拼出来。
 *
 * - 没有 courseId：刚从首页过来，把 start 交给后端，成功后由页面换到这门课的网址。
 * - 有 courseId：读建课状态，AI 的步骤在跑时轮询；问卷从底部升起，交了变成回执；
 *   最后是两张卡片。
 */
export function CourseBuildView({
  courseId,
  start,
  onStarted,
  onLeave,
}: {
  courseId: string | undefined
  start: CourseBuildStartInput | null
  /** 课程建好了，换到它的网址。 */
  onStarted: (courseId: string) => void
  /** 课删掉了，或者要回首页重新设置。 */
  onLeave: () => void
}) {
  const queryClient = useQueryClient()
  const scrollRef = useRef<HTMLDivElement>(null)
  const followToBottom = useStickToBottom(scrollRef)
  const [today] = useState(() => new Date())

  const requestId = start?.requestId ?? 'none'
  const { mutate: startCourse } = useStartCourseMutation(requestId)
  const startState = useStartCourseState(requestId)
  const startBody = useMemo(
    () => (start ? toStartCourseRequest(start, today) : null),
    [start, today]
  )
  useEffect(() => {
    if (courseId || !startBody || sentStartRequests.has(startBody.requestId)) return
    sentStartRequests.add(startBody.requestId)
    startCourse(startBody)
  }, [courseId, startBody, startCourse])
  const startedId = startState?.status === 'success' ? startState.data?.courseId : undefined
  useEffect(() => {
    if (!courseId && startedId) onStarted(startedId)
  }, [courseId, onStarted, startedId])

  const buildQuery = useCourseBuildQuery(courseId)
  const build = buildQuery.data
  const retry = useRetryBuildMutation(courseId ?? '')
  const deletion = useDeleteCourseMutation()
  const [deleteOpen, setDeleteOpen] = useState(false)

  // 课程名出现（课表排好了）时刷新侧边栏的课程列表：那里没名字时写的是原话。
  const courseName = build?.name
  useEffect(() => {
    void queryClient.invalidateQueries({ queryKey: coursesListQueryKey })
  }, [courseName, queryClient])

  const openRound =
    courseId && build?.status === 'waiting_user' && build.questionnaire?.questions.length
      ? build.questionnaire
      : null
  const questionnaire = useBuildQuestionnaire(courseId ?? '', openRound)
  const dockOpen = openRound !== null && !questionnaire.minimized

  const notFound = isNotFoundError(buildQuery.error)

  const renderItem = (item: BuildStreamItem, current: CourseBuild) => {
    switch (item.kind) {
      case 'request':
        return <RequestBubble key="request" id={current.courseId} text={item.text} />
      case 'status':
        return <BuildStatusRow key={item.key} text={item.text} />
      case 'failure':
        return (
          <BuildFailureRow
            key={item.key}
            text={item.text}
            problems={item.problems}
            action={{
              label: BUILD_PAGE_TEXT.retry,
              retry: true,
              pending: retry.isPending,
              pendingLabel: BUILD_STATUS_TEXT.retrying,
              onClick: () => retry.mutate(),
            }}
          />
        )
      case 'receipt':
        return <SubmittedRound key={`receipt-${item.round.round}`} round={item.round} />
      case 'cards':
        return (
          <BuildCards
            key="cards"
            build={current}
            onCancel={() => setDeleteOpen(true)}
          />
        )
    }
  }

  const renderStart = () => {
    if (!start) return null
    const failure =
      startState?.status === 'error' ? describeStartError(startState.error) : null
    return (
      <div className="flex flex-col gap-8 py-6">
        <RequestBubble id={`start-${start.requestId}`} text={start.text} />
        {failure ? (
          <BuildFailureRow
            text={failure.text}
            action={
              failure.action === 'retry'
                ? {
                    label: BUILD_PAGE_TEXT.retry,
                    retry: true,
                    onClick: () => startBody && startCourse(startBody),
                  }
                : { label: BUILD_PAGE_TEXT.backHome, onClick: onLeave }
            }
          />
        ) : (
          <BuildStatusRow text={BUILD_STATUS_TEXT.submitting} />
        )}
      </div>
    )
  }

  const renderBody = () => {
    if (!courseId) return renderStart()
    if (notFound) {
      return (
        <CenteredNotice>
          <p className="text-sm text-zinc-400">{BUILD_PAGE_TEXT.notFound}</p>
        </CenteredNotice>
      )
    }
    if (!build) {
      return buildQuery.isError ? (
        <CenteredNotice>
          <p className="text-sm text-zinc-400">{BUILD_PAGE_TEXT.loadFailed}</p>
          <Button
            type="button"
            variant="outline"
            size="xs"
            className="rounded-full bg-transparent"
            onClick={() => void buildQuery.refetch()}
          >
            {BUILD_PAGE_TEXT.retry}
          </Button>
        </CenteredNotice>
      ) : (
        <CenteredNotice>
          <p className="animate-pulse text-sm text-zinc-400">{BUILD_STATUS_TEXT.loading}</p>
        </CenteredNotice>
      )
    }
    const items = buildStreamItems(build, { connectionLost: buildQuery.isRefetchError })
    return (
      <div className="flex flex-col gap-8 py-6">
        {items.map((item) => renderItem(item, build))}
        {/* 收起的问卷那一行的位置，一直留着：空的时候用负边距抵掉列表的行距，不占地方。 */}
        <div className="-mt-8">
          {openRound && questionnaire.minimized ? (
            <ConversationQuestionnaireCollapsed
              className="pt-4"
              questions={questionnaire.questions}
              index={questionnaire.index}
              draft={questionnaire.draft}
              onRestore={() => {
                followToBottom()
                questionnaire.setMinimized(false)
              }}
            />
          ) : null}
        </div>
      </div>
    )
  }

  return (
    <>
      <ConversationLayout
        scrollRef={scrollRef}
        showShare={false}
        input={NO_INPUT}
        inputHidden
        inputDock={
          dockOpen ? (
            <ConversationQuestionnaireDock
              questions={questionnaire.questions}
              index={questionnaire.index}
              draft={questionnaire.draft}
              customText={questionnaire.pendingText}
              customMaxLength={ANSWER_MAX_LENGTH}
              onCustomTextChange={questionnaire.setPendingText}
              onCustomAnswer={questionnaire.write}
              onAnswer={questionnaire.answer}
              onIndexChange={questionnaire.goTo}
              onMinimize={() => {
                followToBottom()
                questionnaire.setMinimized(true)
              }}
              onSubmit={() => {
                followToBottom()
                questionnaire.submit()
              }}
              requireAllAnswered
              submitting={questionnaire.submitting}
              submitError={questionnaire.submitError}
            />
          ) : null
        }
        moreMenu={
          <BuildMoreMenu
            disabled={!courseId || !build || deletion.isPending}
            onDelete={() => setDeleteOpen(true)}
          />
        }
      >
        {renderBody()}
      </ConversationLayout>

      {courseId && build ? (
        <DeleteCourseDialog
          open={deleteOpen}
          onOpenChange={setDeleteOpen}
          courseTitle={build.name}
          originalRequest={build.originalRequest}
          isPending={deletion.isPending}
          isError={deletion.isError}
          onConfirm={() =>
            deletion.mutate(
              { courseId },
              {
                onSuccess: () => {
                  setDeleteOpen(false)
                  onLeave()
                },
              }
            )
          }
        />
      ) : null}
    </>
  )
}
