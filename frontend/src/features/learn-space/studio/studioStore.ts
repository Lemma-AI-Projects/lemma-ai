import { create } from 'zustand'

import type { AgentTone, LearnSpaceView, ThemeMode, VisualScheme } from './types'

/**
 * Learn Space Studio 壳层 UI 状态。
 *
 * 只保存纯 UI 瞬态（视角、导向、抽屉/命令面板开关、选中项、主题），
 * 业务数据一律走 TanStack Query 对接真实后端；不再把可持久化业务数据塞进
 * localStorage 伪持久化。主题也只挂在 Studio 根容器上，不触碰
 * `document.documentElement`。
 */
export type StudioTheme = ThemeMode

export type StudioView = LearnSpaceView

export type StudioGridOrientation = 'goal' | 'explore' | 'reflect' | 'files'

export type StudioAgentTone = AgentTone

const STUDIO_THEME_STORAGE_KEY = 'learn_space_studio_theme'

function readStoredTheme(): StudioTheme {
  try {
    const saved = window.localStorage.getItem(STUDIO_THEME_STORAGE_KEY)
    return saved === 'light' || saved === 'dark' ? saved : 'dark'
  } catch {
    return 'dark'
  }
}

function persistTheme(theme: StudioTheme) {
  try {
    window.localStorage.setItem(STUDIO_THEME_STORAGE_KEY, theme)
  } catch {
    // ignore storage errors（隐私模式等）
  }
}

export interface StudioShellState {
  theme: StudioTheme
  activeView: StudioView
  gridOrientation: StudioGridOrientation
  isAgentDrawerOpen: boolean
  commandPaletteOpen: boolean
  selectedArtifactId: string | null
  agentTone: StudioAgentTone
  scheme: VisualScheme
  leftRailCollapsed: boolean

  setTheme: (theme: StudioTheme) => void
  toggleTheme: () => void
  setActiveView: (view: StudioView) => void
  setGridOrientation: (orientation: StudioGridOrientation) => void
  setAgentDrawerOpen: (open: boolean) => void
  toggleAgentDrawer: () => void
  setCommandPaletteOpen: (open: boolean) => void
  toggleCommandPalette: () => void
  setSelectedArtifactId: (artifactId: string | null) => void
  setAgentTone: (tone: StudioAgentTone) => void
  setScheme: (scheme: VisualScheme) => void
  setLeftRailCollapsed: (collapsed: boolean) => void
  resetStudioShell: () => void
}

const initialShellState = {
  theme: readStoredTheme(),
  activeView: 'agent' as StudioView,
  gridOrientation: 'goal' as StudioGridOrientation,
  isAgentDrawerOpen: false,
  commandPaletteOpen: false,
  selectedArtifactId: null as string | null,
  agentTone: 'poetic' as StudioAgentTone,
  scheme: 'gouache' as VisualScheme,
  leftRailCollapsed: false,
}

export const useStudioShellStore = create<StudioShellState>((set, get) => ({
  ...initialShellState,

  setTheme: (theme) => {
    persistTheme(theme)
    set({ theme })
  },
  toggleTheme: () => {
    const next: StudioTheme = get().theme === 'dark' ? 'light' : 'dark'
    persistTheme(next)
    set({ theme: next })
  },
  setActiveView: (activeView) => set({ activeView }),
  setGridOrientation: (gridOrientation) => set({ gridOrientation }),
  setAgentDrawerOpen: (isAgentDrawerOpen) => set({ isAgentDrawerOpen }),
  toggleAgentDrawer: () =>
    set((state) => ({ isAgentDrawerOpen: !state.isAgentDrawerOpen })),
  setCommandPaletteOpen: (commandPaletteOpen) => set({ commandPaletteOpen }),
  toggleCommandPalette: () =>
    set((state) => ({ commandPaletteOpen: !state.commandPaletteOpen })),
  setSelectedArtifactId: (selectedArtifactId) => set({ selectedArtifactId }),
  setAgentTone: (agentTone) => set({ agentTone }),
  setScheme: (scheme) => set({ scheme }),
  setLeftRailCollapsed: (leftRailCollapsed) => set({ leftRailCollapsed }),
  resetStudioShell: () =>
    set((state) => ({
      activeView: initialShellState.activeView,
      gridOrientation: initialShellState.gridOrientation,
      isAgentDrawerOpen: initialShellState.isAgentDrawerOpen,
      commandPaletteOpen: initialShellState.commandPaletteOpen,
      selectedArtifactId: initialShellState.selectedArtifactId,
      agentTone: initialShellState.agentTone,
      scheme: initialShellState.scheme,
      leftRailCollapsed: initialShellState.leftRailCollapsed,
      // 主题是用户偏好，reset 时保留
      theme: state.theme,
    })),
}))
