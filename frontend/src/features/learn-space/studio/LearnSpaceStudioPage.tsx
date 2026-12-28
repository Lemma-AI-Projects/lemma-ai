import {
  useCallback,
  useEffect,
  useMemo,
  useState,
  type ComponentType,
} from 'react'
import { useQueryClient } from '@tanstack/react-query'
import {
  ArrowLeft,
  BookText,
  Compass,
  LayoutGrid,
  Moon,
  Sun,
  Waypoints,
} from 'lucide-react'
import { Link, useNavigate, useParams } from 'react-router-dom'

import { useAuth } from '@/features/auth/useAuth'
import {
  currentUserQueryKey,
  useCurrentUser,
} from '@/features/auth/useCurrentUser'
import {
  useProjectQuery,
  useProjectsQuery,
} from '@/features/project/projectApi'
import { supabase } from '@/lib/supabaseClient'

import { useStudioAgentChat } from './adapters/agentAdapter'
import { GlobalAgentDrawer } from './agent/GlobalAgentDrawer'
import { GlobalAgentPage } from './agent/GlobalAgentPage'
import { STUDIO_STARTER_PROMPTS } from './agent/starterPrompts'
import {
  CommandPaletteModal,
  stripMarkdownForSearch,
  type CommandPaletteItem,
} from './shell/CommandPaletteModal'
import { LeftRail } from './shell/LeftRail'
import { ViewSwitchCapsule } from './shell/ViewSwitchCapsule'
import { formatStudioRelativeTime } from './time'
import { useStudioShellStore } from './studioStore'
import type {
  AgentContextRef,
  AgentCrystallizeSuggestion,
  AgentPersonaMode,
  ContextSourceView,
  LearnSpaceView,
} from './types'
import '@/features/learn-space/studio/studio.css'

type PlaceholderView = Exclude<LearnSpaceView, 'agent'>

const PLACEHOLDER_VIEW_META: Record<
  PlaceholderView,
  {
    label: string
    title: string
    description: string
    Icon: ComponentType<{ className?: string }>
  }
> = {
  grid: {
    label: 'Grid',
    title: 'Grid · 空间概览',
    description:
      'Grid 视图的目标聚焦、跨领域探索与资料库将在后续迁移阶段接入真实空间数据。',
    Icon: LayoutGrid,
  },
  canvas: {
    label: 'Canvas',
    title: 'Canvas · 认知画布',
    description:
      'Canvas 视图的认知轨迹与节点图谱将在后续迁移阶段接入真实页面与 Seria 状态。',
    Icon: Waypoints,
  },
  wandering: {
    label: 'Wandering',
    title: 'Wandering · 漫游桌面',
    description:
      'Wandering 视图的可拖拽桌面与卡片将在后续迁移阶段接入真实空间素材与 Seria 提案。',
    Icon: Compass,
  },
  notes: {
    label: 'Notes',
    title: 'Notes · 笔记工作室',
    description:
      'Notes 视图的双链笔记与 Markdown 编辑将在后续迁移阶段接入真实页面数据。',
    Icon: BookText,
  },
}

function StudioViewPlaceholder({
  view,
  spaceName,
}: {
  view: PlaceholderView
  spaceName: string
}) {
  const meta = PLACEHOLDER_VIEW_META[view]
  const { Icon } = meta
  return (
    <div className="relative z-10 flex h-full w-full items-center justify-center px-6">
      <div className="liquid-glass-surface relative w-full max-w-lg rounded-3xl p-8 text-center">
        <div className="mx-auto mb-4 flex h-11 w-11 items-center justify-center rounded-2xl bg-stone-900/[0.06] text-stone-700 dark:bg-white/[0.08] dark:text-zinc-200">
          <Icon className="h-5 w-5" />
        </div>
        <p className="font-mono-tabular mb-2 text-[11px] uppercase tracking-[0.22em] text-[color:var(--ink-muted)]">
          {meta.label} · Studio
        </p>
        <h2 className="font-display text-xl font-semibold text-[color:var(--ink-primary)]">
          {meta.title}
        </h2>
        <p className="mt-2 text-sm text-[color:var(--ink-secondary)]">
          {spaceName}
        </p>
        <p className="mx-auto mt-3 max-w-sm text-[13px] leading-relaxed text-[color:var(--ink-secondary)]">
          {meta.description}
        </p>
        <p className="mt-4 text-xs text-[color:var(--ink-muted)]">
          当前阶段可直接使用 Global Agent 进行真实流式对话。
        </p>
      </div>
    </div>
  )
}

/**
 * Learn Space Studio 并行灰度入口（/learn-spaces/:id/studio）。
 *
 * M1：壳层（LeftRail / ViewSwitchCapsule / CommandPaletteModal）接入真实空间、
 * 项目切换与多视图导航；Global Agent 主页与抽屉直连真实 SSE 对话与历史回填，
 * 其余视图在本阶段保留诚实占位，不渲染任何原型 Mock 内容。
 */
export function LearnSpaceStudioPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const { session } = useAuth()

  const projectQuery = useProjectQuery(id)
  const projectsQuery = useProjectsQuery()
  const currentUserQuery = useCurrentUser()

  const activeView = useStudioShellStore((state) => state.activeView)
  const setActiveView = useStudioShellStore((state) => state.setActiveView)
  const theme = useStudioShellStore((state) => state.theme)
  const setTheme = useStudioShellStore((state) => state.setTheme)
  const agentTone = useStudioShellStore((state) => state.agentTone)
  const setAgentTone = useStudioShellStore((state) => state.setAgentTone)
  const scheme = useStudioShellStore((state) => state.scheme)
  const setScheme = useStudioShellStore((state) => state.setScheme)
  const isAgentDrawerOpen = useStudioShellStore(
    (state) => state.isAgentDrawerOpen
  )
  const setAgentDrawerOpen = useStudioShellStore(
    (state) => state.setAgentDrawerOpen
  )
  const toggleAgentDrawer = useStudioShellStore(
    (state) => state.toggleAgentDrawer
  )
  const commandPaletteOpen = useStudioShellStore(
    (state) => state.commandPaletteOpen
  )
  const setCommandPaletteOpen = useStudioShellStore(
    (state) => state.setCommandPaletteOpen
  )
  const toggleCommandPalette = useStudioShellStore(
    (state) => state.toggleCommandPalette
  )

  const [conversationId, setConversationId] = useState<string | null>(null)
  const [inputText, setInputText] = useState('')
  const [personaMode, setPersonaMode] =
    useState<AgentPersonaMode>('rym-default')
  const [pinnedContexts, setPinnedContexts] = useState<AgentContextRef[]>([])
  const [quotedExcerpt, setQuotedExcerpt] = useState<string | null>(null)
  const [autoContextIncluded, setAutoContextIncluded] = useState(true)

  const handleConversationAdopted = useCallback((nextId: string) => {
    setConversationId(nextId)
  }, [])
  const handleRestoreDraft = useCallback((text: string) => {
    setInputText(text)
  }, [])

  const agent = useStudioAgentChat({
    projectId: id,
    conversationId,
    onConversationAdopted: handleConversationAdopted,
    onRestoreDraft: handleRestoreDraft,
  })

  // 切换项目路由时重置本页会话态（聊天 hook 随 conversationId 变化自动中止/重置）。
  useEffect(() => {
    setConversationId(null)
    setInputText('')
    setPinnedContexts([])
    setQuotedExcerpt(null)
  }, [id])

  const project = projectQuery.data
  const spaceName =
    project?.name ??
    (projectQuery.isLoading ? '加载学习空间…' : '学习空间')

  const projects = useMemo(
    () =>
      (projectsQuery.data ?? []).map((item) => ({
        id: item.id,
        name: item.name,
      })),
    [projectsQuery.data]
  )

  const emailPrefix = session?.user.email?.split('@')[0] || ''
  const userName =
    currentUserQuery.data?.nickname ?? (emailPrefix || undefined)
  const userInitial =
    currentUserQuery.data?.avatarLabel ??
    (userName ? Array.from(userName)[0]?.toUpperCase() : undefined)

  const handleSignOut = useCallback(async () => {
    const { error } = await supabase.auth.signOut()
    if (error) {
      console.error('Failed to sign out', error)
      return
    }
    queryClient.removeQueries({ queryKey: currentUserQueryKey })
  }, [queryClient])

  const handleSwitchProject = useCallback(
    (projectId: string) => {
      if (!projectId || projectId === id) return
      agent.stop()
      setConversationId(null)
      setInputText('')
      setPinnedContexts([])
      setQuotedExcerpt(null)
      navigate(`/learn-spaces/${projectId}/studio`)
    },
    [agent, id, navigate]
  )

  const handleOpenClassicWorkspace = useCallback(() => {
    if (!id) return
    navigate(`/learn-spaces/${id}`)
  }, [id, navigate])

  const handleSend = useCallback(
    (overridePrompt?: string) => {
      const raw = (overridePrompt ?? inputText).trim()
      if (!raw || agent.loading) return
      const contextPrefix =
        pinnedContexts.length > 0
          ? `引用空间资料：${pinnedContexts
              .map((ctx) => `《${ctx.title}》`)
              .join('、')}\n\n`
          : ''
      agent.send(`${contextPrefix}${raw}`)
      if (!overridePrompt) setInputText('')
      setPinnedContexts([])
    },
    [agent, inputText, pinnedContexts]
  )

  const handleTogglePinContext = useCallback((ctx: AgentContextRef) => {
    setPinnedContexts((prev) =>
      prev.some((item) => item.id === ctx.id)
        ? prev.filter((item) => item.id !== ctx.id)
        : [...prev, ctx]
    )
  }, [])

  const handleResetThread = useCallback(() => {
    agent.stop()
    setConversationId(null)
    setInputText('')
    setPinnedContexts([])
    setQuotedExcerpt(null)
  }, [agent])

  const handleSelectRecentConversation = useCallback(
    (nextId: string) => {
      agent.stop()
      setConversationId(nextId)
      setPinnedContexts([])
      setQuotedExcerpt(null)
      setActiveView('agent')
    },
    [agent, setActiveView]
  )

  const handleCrystallize = useCallback(
    (_messageId: string, _suggestion: AgentCrystallizeSuggestion) => undefined,
    []
  )

  const handleJumpToSource = useCallback(
    (sourceView: ContextSourceView, _refId: string, _snippet?: string) => {
      const nextView: LearnSpaceView =
        sourceView === 'pdf' ? 'grid' : sourceView
      setActiveView(nextView)
      setAgentDrawerOpen(false)
    },
    [setActiveView, setAgentDrawerOpen]
  )

  // 全局快捷键：⌘/Ctrl+K 切换命令面板，⌘/Ctrl+J 切换 Agent 抽屉，Esc 关闭抽屉。
  // 输入框 / 文本域聚焦时让位给输入本身（命令面板内部的 Esc 由其自身处理）。
  useEffect(() => {
    const isEditableTarget = (target: EventTarget | null) => {
      if (!(target instanceof HTMLElement)) return false
      const tag = target.tagName
      return (
        tag === 'INPUT' ||
        tag === 'TEXTAREA' ||
        tag === 'SELECT' ||
        target.isContentEditable
      )
    }

    const onKeyDown = (event: KeyboardEvent) => {
      if (isEditableTarget(event.target)) return
      const mod = event.metaKey || event.ctrlKey
      if (mod && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        toggleCommandPalette()
      } else if (mod && event.key.toLowerCase() === 'j') {
        event.preventDefault()
        toggleAgentDrawer()
      } else if (event.key === 'Escape') {
        setAgentDrawerOpen(false)
      }
    }

    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [
    setAgentDrawerOpen,
    toggleAgentDrawer,
    toggleCommandPalette,
  ])

  const commandItems = useMemo<CommandPaletteItem[]>(() => {
    const items: CommandPaletteItem[] = []

    for (const item of projectsQuery.data ?? []) {
      if (item.id === id) continue
      items.push({
        id: `project:${item.id}`,
        category: 'project',
        title: `切换到 ${item.name}`,
        snippet: '切换到该学习空间的 Studio',
        searchText: `${item.name} 学习空间 项目 切换`,
        dateLabel: '空间',
        action: () => handleSwitchProject(item.id),
      })
    }

    for (const conversation of agent.recentConversations) {
      const snippet = conversation.lastMessage
        ? stripMarkdownForSearch(conversation.lastMessage).slice(0, 80)
        : '打开这段已保存的空间对话'
      items.push({
        id: `chat:${conversation.id}`,
        category: 'chat',
        title: conversation.title,
        snippet,
        searchText: `${conversation.title} ${conversation.lastMessage ?? ''}`,
        dateLabel: formatStudioRelativeTime(conversation.updatedAt),
        action: () => handleSelectRecentConversation(conversation.id),
      })
    }

    for (const file of agent.spaceFiles) {
      items.push({
        id: `doc:${file.id}`,
        category: 'doc',
        title: file.name,
        snippet: `${file.folderLabel}${file.extension ? ` · ${file.extension}` : ''}`,
        searchText: `${file.name} ${file.folderLabel} ${file.extension}`,
        dateLabel: '资料',
        action: () => setActiveView('grid'),
      })
    }

    return items
  }, [
    agent.recentConversations,
    agent.spaceFiles,
    handleSelectRecentConversation,
    handleSwitchProject,
    id,
    projectsQuery.data,
    setActiveView,
  ])

  const handleRetryLast = agent.canRetry ? agent.retry : undefined

  if (projectQuery.isError && !project) {
    return (
      <div
        className={`learn-space-studio${
          theme === 'dark' ? ' dark' : ''
        }`}
        data-studio-project={id}
        style={{ colorScheme: theme }}
      >
        <div className="studio-ambient-bg flex h-screen w-screen items-center justify-center px-6">
          <div className="liquid-glass-surface relative w-full max-w-lg rounded-3xl p-8 text-center">
            <p className="font-mono-tabular mb-2 text-[11px] uppercase tracking-[0.22em] text-[color:var(--ink-muted)]">
              Learn Space Studio
            </p>
            <h1 className="font-display text-2xl font-semibold text-[color:var(--ink-primary)]">
              未能读取该学习空间
            </h1>
            <p className="mx-auto mt-3 max-w-sm text-sm leading-relaxed text-[color:var(--ink-secondary)]">
              请确认链接有效，或返回学习空间工作台。
            </p>
            <div className="mt-6 flex items-center justify-center gap-3">
              <Link
                to={id ? `/learn-spaces/${id}` : '/learn-spaces'}
                className="inline-flex items-center gap-1.5 rounded-full border border-[color:var(--hairline)] px-4 py-2 text-xs font-medium text-[color:var(--ink-secondary)] transition-colors hover:text-[color:var(--ink-primary)]"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                返回学习空间工作台
              </Link>
              <button
                type="button"
                onClick={() =>
                  setTheme(theme === 'dark' ? 'light' : 'dark')
                }
                className="inline-flex items-center gap-1.5 rounded-full border border-[color:var(--hairline)] px-4 py-2 text-xs font-medium text-[color:var(--ink-secondary)] transition-colors hover:text-[color:var(--ink-primary)]"
                aria-label="切换 Studio 主题"
              >
                {theme === 'dark' ? (
                  <Sun className="h-3.5 w-3.5" />
                ) : (
                  <Moon className="h-3.5 w-3.5" />
                )}
                {theme === 'dark' ? '浅色' : '深色'}
              </button>
            </div>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div
      className={`learn-space-studio${theme === 'dark' ? ' dark' : ''}`}
      data-studio-project={id}
      style={{ colorScheme: theme }}
    >
      <div className="studio-ambient-bg flex h-screen w-screen overflow-hidden text-stone-900 dark:text-zinc-100">
        <LeftRail
          activeView={activeView}
          spaceName={spaceName}
          projects={projects}
          currentProjectId={id}
          onSwitchProject={handleSwitchProject}
          onOpenClassicWorkspace={handleOpenClassicWorkspace}
          userName={userName}
          userInitial={userInitial}
          onSignOut={() => {
            void handleSignOut()
          }}
          onChangeView={setActiveView}
          onOpenCommandPalette={() => setCommandPaletteOpen(true)}
          onToggleAgentDrawer={toggleAgentDrawer}
          onOpenAgentPage={() => setActiveView('agent')}
          agentTone={agentTone}
          onChangeAgentTone={setAgentTone}
          scheme={scheme}
          onChangeScheme={setScheme}
          theme={theme}
          onChangeTheme={setTheme}
        />

        <div className="relative flex h-full min-w-0 flex-1 flex-col">
          <main className="relative h-full w-full flex-1 overflow-hidden">
            {activeView === 'agent' ? (
              <div className="absolute inset-0">
                <GlobalAgentPage
                  messages={agent.messages}
                  inputText={inputText}
                  onChangeInput={setInputText}
                  onSend={handleSend}
                  onStop={agent.stop}
                  onRetryLast={handleRetryLast}
                  loading={agent.loading}
                  error={agent.error}
                  isLoadingHistory={agent.isLoadingHistory}
                  historyError={agent.historyError}
                  onRetryHistory={agent.retryHistory}
                  userName={userName}
                  personaMode={personaMode}
                  onChangePersonaMode={setPersonaMode}
                  autoContext={null}
                  autoContextIncluded={autoContextIncluded}
                  onToggleAutoContext={() =>
                    setAutoContextIncluded((value) => !value)
                  }
                  pinnedContexts={pinnedContexts}
                  onTogglePinContext={handleTogglePinContext}
                  availableContexts={agent.availableContexts}
                  quotedExcerpt={quotedExcerpt}
                  onClearQuotedExcerpt={() => setQuotedExcerpt(null)}
                  recentConversations={agent.recentConversations}
                  onSelectRecentConversation={handleSelectRecentConversation}
                  onResetThread={handleResetThread}
                  onCrystallizeToWandering={handleCrystallize}
                  onCrystallizeToCanvas={handleCrystallize}
                  onJumpToSource={handleJumpToSource}
                  spaceFiles={agent.spaceFiles}
                  onBrowseGrid={() => setActiveView('grid')}
                  onBrowseCanvas={() => setActiveView('canvas')}
                />
              </div>
            ) : (
              <div className="absolute inset-0">
                <div className="absolute right-4 top-4 z-30">
                  <ViewSwitchCapsule
                    activeView={activeView}
                    onChangeView={setActiveView}
                  />
                </div>
                <StudioViewPlaceholder
                  view={activeView}
                  spaceName={spaceName}
                />
              </div>
            )}

            <GlobalAgentDrawer
              open={isAgentDrawerOpen && activeView !== 'agent'}
              activeView={activeView}
              messages={agent.messages}
              starterPrompts={[...STUDIO_STARTER_PROMPTS]}
              recentConversation={agent.recentConversations[0] ?? null}
              inputText={inputText}
              onChangeInput={setInputText}
              onSend={handleSend}
              onStop={agent.stop}
              onRetryLast={handleRetryLast}
              loading={agent.loading}
              error={agent.error}
              userName={userName}
              personaMode={personaMode}
              onChangePersonaMode={setPersonaMode}
              autoContext={null}
              autoContextIncluded={autoContextIncluded}
              onToggleAutoContext={() =>
                setAutoContextIncluded((value) => !value)
              }
              pinnedContexts={pinnedContexts}
              onTogglePinContext={handleTogglePinContext}
              availableContexts={agent.availableContexts}
              quotedExcerpt={quotedExcerpt}
              onClearQuotedExcerpt={() => setQuotedExcerpt(null)}
              onSelectRecentConversation={handleSelectRecentConversation}
              onResetThread={handleResetThread}
              onCrystallizeToWandering={handleCrystallize}
              onCrystallizeToCanvas={handleCrystallize}
              onJumpToSource={handleJumpToSource}
              onClose={() => setAgentDrawerOpen(false)}
            />

            <CommandPaletteModal
              open={commandPaletteOpen}
              onClose={() => setCommandPaletteOpen(false)}
              items={commandItems}
              onSwitchView={setActiveView}
            />
          </main>
        </div>
      </div>
    </div>
  )
}
