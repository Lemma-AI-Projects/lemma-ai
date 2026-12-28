import React, { useCallback, useEffect, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import {
  ArrowLeft,
  BookOpen,
  Check,
  ChevronRight,
  Command,
  Compass,
  Layers,
  LayoutGrid,
  LogOut,
  MessageSquareText,
  Moon,
  Palette,
  PanelLeftClose,
  PanelLeftOpen,
  RotateCcw,
  Search,
  Sparkles,
  Sun,
  Waypoints,
} from 'lucide-react';

import type { LearnSpaceView } from './ViewSwitchCapsule';
import type { AgentTone, ThemeMode, VisualScheme } from '../types';
import { studioAssets } from '../studioAssets';

export type RailFilterMode = 'all' | 'glass-only' | 'priority';

type SubmenuKey = 'theme' | 'scheme' | 'tone' | null;

const STORAGE_KEY_COLLAPSED = 'learnspace.sidebar.collapsed';
const STORAGE_KEY_WIDTH = 'learnspace.sidebar.width';

const COLLAPSED_WIDTH = 56;
const MIN_EXPANDED_WIDTH = 184;
const MAX_EXPANDED_WIDTH = 272;
const DEFAULT_EXPANDED_WIDTH = 224;
const SNAP_COLLAPSE_THRESHOLD = 128;

const LENS_SPRING = {
  type: 'spring' as const,
  stiffness: 420,
  damping: 34,
  mass: 0.8,
};

export interface LeftRailProjectOption {
  id: string;
  name: string;
}

interface LeftRailProps {
  activeView: LearnSpaceView;
  /** 当前真实学习空间名（来自 /projects/:id）。 */
  spaceName: string;
  /** 真实项目列表，用于在账户菜单里切换学习空间。 */
  projects?: LeftRailProjectOption[];
  currentProjectId?: string;
  onSwitchProject?: (projectId: string) => void;
  onOpenClassicWorkspace?: () => void;
  userName?: string;
  userInitial?: string;
  onSignOut?: () => void;
  onChangeView: (view: LearnSpaceView) => void;
  onToggleFilter?: (mode: RailFilterMode) => void;
  onOpenCommandPalette: () => void;
  onToggleAgentDrawer: () => void;
  onOpenAgentPage?: () => void;
  onOpenArtifactWorkspace?: () => void;
  onTidyDesktop?: () => void;
  onQuickSwitchNote?: () => void;
  agentTone: AgentTone;
  onChangeAgentTone: (tone: AgentTone) => void;
  scheme: VisualScheme;
  onChangeScheme: (scheme: VisualScheme) => void;
  theme: ThemeMode;
  onChangeTheme: (theme: ThemeMode) => void;
}

function clampWidth(val: number): number {
  return Math.min(MAX_EXPANDED_WIDTH, Math.max(MIN_EXPANDED_WIDTH, Math.round(val)));
}

function readInitialCollapsed(): boolean {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY_COLLAPSED);
    if (raw === '0') return false;
    return true;
  } catch {
    return true;
  }
}

function readInitialWidth(): number {
  try {
    const raw = Number(window.localStorage.getItem(STORAGE_KEY_WIDTH));
    if (Number.isFinite(raw) && raw >= MIN_EXPANDED_WIDTH) {
      return clampWidth(raw);
    }
    return DEFAULT_EXPANDED_WIDTH;
  } catch {
    return DEFAULT_EXPANDED_WIDTH;
  }
}

const LemmaLogoMark: React.FC<{ className?: string }> = ({
  className = 'w-[18px] h-[18px]',
}) => (
  <span
    className={`relative inline-flex items-center justify-center shrink-0 ${className}`}
  >
    {/* Light mode: warm terracotta mark blended cleanly onto vellum glass */}
    <span className="relative block w-full h-full isolate mix-blend-multiply dark:hidden">
      <img
        src={studioAssets.logo}
        alt="Lemma AI"
        draggable={false}
        className="w-full h-full object-contain brightness-105 contrast-125"
      />
      <span
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-gradient-to-br from-[#D97757] to-[#B85739] mix-blend-screen"
      />
    </span>
    {/* Dark mode: luminous warm coral-pearl mark floating on obsidian glass */}
    <span className="relative hidden w-full h-full isolate mix-blend-screen dark:block">
      <img
        src={studioAssets.logo}
        alt="Lemma AI"
        draggable={false}
        className="w-full h-full object-contain brightness-105 contrast-125 invert"
      />
      <span
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-gradient-to-br from-[#F6CDB9] via-[#E89373] to-[#D97757] mix-blend-multiply"
      />
    </span>
  </span>
);

interface FloatingTipProps {
  visible: boolean;
  label: string;
  shortcut?: string;
}

const FloatingTip: React.FC<FloatingTipProps> = ({ visible, label, shortcut }) => (
  <AnimatePresence>
    {visible && (
      <motion.div
        role="tooltip"
        initial={{ opacity: 0, x: -5, scale: 0.96 }}
        animate={{ opacity: 1, x: 0, scale: 1 }}
        exit={{ opacity: 0, x: -4, scale: 0.96 }}
        transition={{ duration: 0.14, ease: [0.16, 1, 0.3, 1] }}
        className="pointer-events-none absolute left-[calc(100%+12px)] top-1/2 -translate-y-1/2 z-[60] sidebar-optical-tooltip rounded-xl px-2.5 py-1.5 flex items-center gap-2 whitespace-nowrap"
      >
        <span className="text-[12px] font-medium text-stone-800 dark:text-[#F3F2EE]">
          {label}
        </span>
        {shortcut && (
          <kbd className="font-mono-tabular text-[10px] px-1.5 py-0.5 rounded-md bg-stone-900/[0.05] dark:bg-white/[0.07] text-stone-500 dark:text-white/55">
            {shortcut}
          </kbd>
        )}
      </motion.div>
    )}
  </AnimatePresence>
);

export const LeftRail: React.FC<LeftRailProps> = ({
  activeView,
  spaceName,
  projects,
  currentProjectId,
  onSwitchProject,
  onOpenClassicWorkspace,
  userName,
  userInitial,
  onSignOut,
  onChangeView,
  onToggleFilter,
  onOpenCommandPalette,
  onToggleAgentDrawer,
  onOpenAgentPage,
  onOpenArtifactWorkspace,
  onTidyDesktop,
  onQuickSwitchNote,
  agentTone,
  onChangeAgentTone,
  scheme,
  onChangeScheme,
  theme,
  onChangeTheme,
}) => {
  const displayName = userName?.trim() || '我的账户';
  const displayInitial =
    userInitial?.trim() || Array.from(displayName)[0]?.toUpperCase() || 'U';
  const [collapsed, setCollapsed] = useState<boolean>(readInitialCollapsed);
  const [expandedWidth, setExpandedWidth] = useState<number>(readInitialWidth);
  const [isResizing, setIsResizing] = useState<boolean>(false);
  const [hoveredKey, setHoveredKey] = useState<string | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [openSubmenu, setOpenSubmenu] = useState<SubmenuKey>(null);

  const railRef = useRef<HTMLDivElement | null>(null);
  const avatarContainerRef = useRef<HTMLDivElement | null>(null);
  const dragStartRef = useRef<{ x: number; startWidth: number } | null>(null);

  const currentCapsuleWidth = collapsed ? COLLAPSED_WIDTH : expandedWidth;

  // Persist collapsed state
  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY_COLLAPSED, collapsed ? '1' : '0');
    } catch {
      // ignore storage errors
    }
  }, [collapsed]);

  // Persist stretched width
  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY_WIDTH, String(expandedWidth));
    } catch {
      // ignore storage errors
    }
  }, [expandedWidth]);

  // Clear tooltips when expanded or opening menu
  useEffect(() => {
    if (!collapsed || menuOpen || isResizing) {
      setHoveredKey(null);
    }
  }, [collapsed, menuOpen, isResizing]);

  const toggleCollapsed = useCallback(() => {
    setHoveredKey(null);
    setCollapsed((prev) => !prev);
  }, []);

  // Keyboard shortcut: Cmd+\ or Ctrl+\
  useEffect(() => {
    const handleShortcut = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key === '\\') {
        const tag = (document.activeElement?.tagName || '').toLowerCase();
        const isEditable =
          tag === 'input' ||
          tag === 'textarea' ||
          (document.activeElement as HTMLElement | null)?.isContentEditable;
        if (isEditable) return;
        e.preventDefault();
        toggleCollapsed();
      }
    };
    window.addEventListener('keydown', handleShortcut);
    return () => window.removeEventListener('keydown', handleShortcut);
  }, [toggleCollapsed]);

  // Avatar menu outside click & Escape handling
  useEffect(() => {
    if (!menuOpen) {
      setOpenSubmenu(null);
      return;
    }

    const handleClickOutside = (e: MouseEvent) => {
      if (
        avatarContainerRef.current &&
        !avatarContainerRef.current.contains(e.target as Node)
      ) {
        setMenuOpen(false);
      }
    };

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        if (openSubmenu) {
          setOpenSubmenu(null);
        } else {
          setMenuOpen(false);
        }
      }
    };

    document.addEventListener('mousedown', handleClickOutside);
    window.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      window.removeEventListener('keydown', handleKeyDown);
    };
  }, [menuOpen, openSubmenu]);

  // Edge drag-to-stretch resizing
  useEffect(() => {
    if (!isResizing) return;

    const handlePointerMove = (e: PointerEvent) => {
      const origin = dragStartRef.current;
      if (!origin) return;
      const delta = e.clientX - origin.x;
      const candidate = origin.startWidth + delta;
      if (candidate < SNAP_COLLAPSE_THRESHOLD) {
        setCollapsed(true);
      } else {
        setCollapsed(false);
        setExpandedWidth(clampWidth(candidate));
      }
    };

    const handlePointerUp = () => {
      dragStartRef.current = null;
      setIsResizing(false);
    };

    window.addEventListener('pointermove', handlePointerMove);
    window.addEventListener('pointerup', handlePointerUp);
    window.addEventListener('pointercancel', handlePointerUp);
    document.body.style.cursor = 'col-resize';

    return () => {
      window.removeEventListener('pointermove', handlePointerMove);
      window.removeEventListener('pointerup', handlePointerUp);
      window.removeEventListener('pointercancel', handlePointerUp);
      document.body.style.cursor = '';
    };
  }, [isResizing]);

  const handleResizePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    e.preventDefault();
    e.stopPropagation();
    setHoveredKey(null);
    dragStartRef.current = {
      x: e.clientX,
      startWidth: collapsed ? COLLAPSED_WIDTH : expandedWidth,
    };
    setIsResizing(true);
  };

  // GPU-only cursor-reactive Fresnel sheen (no React re-render per frame)
  const handleRailPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    const el = railRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    el.style.setProperty('--rail-mx', `${x.toFixed(1)}px`);
    el.style.setProperty('--rail-my', `${y.toFixed(1)}px`);
    el.style.setProperty('--rail-hover', '1');
  };

  const handleRailPointerLeave = () => {
    const el = railRef.current;
    if (el) {
      el.style.setProperty('--rail-hover', '0');
    }
    setHoveredKey(null);
  };

  const closeMenu = () => {
    setOpenSubmenu(null);
    setMenuOpen(false);
  };

  const showTip = (key: string) => collapsed && !menuOpen && !isResizing && hoveredKey === key;

  const viewItems: {
    id: LearnSpaceView;
    label: string;
    subtitle: string;
    Icon: React.ComponentType<{ className?: string }>;
    onClick: () => void;
  }[] = [
    {
      id: 'grid',
      label: 'Grid',
      subtitle: '空间网格',
      Icon: LayoutGrid,
      onClick: () => onChangeView('grid'),
    },
    {
      id: 'canvas',
      label: 'Canvas',
      subtitle: '认知画布',
      Icon: Waypoints,
      onClick: () => onChangeView('canvas'),
    },
    {
      id: 'wandering',
      label: 'Wandering',
      subtitle: '漫游桌面',
      Icon: Compass,
      onClick: () => {
        onChangeView('wandering');
        onToggleFilter?.('all');
      },
    },
  ];

  return (
    <aside
      aria-label="Learn Space 导航导轨"
      className="relative z-[45] h-full shrink-0 py-3 pl-3 pr-1.5 flex items-stretch select-none"
    >
      <div
        ref={railRef}
        onPointerMove={handleRailPointerMove}
        onPointerLeave={handleRailPointerLeave}
        style={{ width: `${currentCapsuleWidth}px` }}
        className={`sidebar-optical-rail rounded-[22px] h-full flex flex-col justify-between py-2.5 ${
          isResizing
            ? ''
            : 'transition-[width] duration-300 ease-[cubic-bezier(0.22,1,0.36,1)]'
        }`}
      >
        {/* Right-edge optical stretch/resize handle */}
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="拖拽调整侧栏宽度，双击切换展开与收起"
          onPointerDown={handleResizePointerDown}
          onDoubleClick={toggleCollapsed}
          className="group absolute -right-2 top-6 bottom-6 w-3 cursor-col-resize z-30 flex items-center justify-center touch-none"
        >
          <span
            className={`w-[1.5px] rounded-full transition-all duration-200 ${
              isResizing
                ? 'h-20 bg-gradient-to-b from-transparent via-[#E89373]/85 to-transparent shadow-[0_0_8px_rgba(232,147,115,0.45)]'
                : 'h-10 bg-transparent group-hover:bg-gradient-to-b group-hover:from-transparent group-hover:via-stone-900/20 group-hover:to-transparent dark:group-hover:via-white/25 group-hover:h-16'
            }`}
          />
        </div>

        {/* Top Cluster */}
        <div className="flex flex-col gap-2 px-2">
          {/* Header Row: Lemma AI Logo + Expand/Collapse toggle */}
          <div
            className={`flex ${
              collapsed
                ? 'flex-col items-center gap-1.5'
                : 'items-center justify-between h-9 px-1'
            }`}
          >
            <div
              className="relative"
              onMouseEnter={() => setHoveredKey('brand')}
              onMouseLeave={() => setHoveredKey(null)}
            >
              <button
                type="button"
                aria-label="Lemma AI"
                onClick={() => onChangeView('grid')}
                className={`flex items-center cursor-pointer group ${
                  collapsed
                    ? 'w-9 h-9 rounded-xl justify-center hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07] transition-colors'
                    : 'gap-2 min-w-0'
                }`}
              >
                <LemmaLogoMark
                  className={collapsed ? 'w-[18px] h-[18px]' : 'w-[17px] h-[17px]'}
                />
                {!collapsed && (
                  <span className="font-display text-[17px] font-semibold tracking-tight text-stone-900 dark:text-[#F3F2EE] truncate group-hover:opacity-80 transition-opacity">
                    Lemma
                  </span>
                )}
              </button>
              <FloatingTip visible={showTip('brand')} label="lemma" />
            </div>

            <div
              className="relative"
              onMouseEnter={() => setHoveredKey('toggle')}
              onMouseLeave={() => setHoveredKey(null)}
            >
              <button
                type="button"
                aria-label={collapsed ? '展开侧栏' : '收起侧栏'}
                aria-expanded={!collapsed}
                onClick={toggleCollapsed}
                className="w-9 h-9 rounded-xl flex items-center justify-center text-stone-600 dark:text-zinc-400 hover:text-stone-950 dark:hover:text-white hover:bg-stone-900/[0.06] dark:hover:bg-white/[0.08] transition-colors cursor-pointer"
              >
                {collapsed ? (
                  <PanelLeftOpen className="w-4 h-4 stroke-[1.8]" />
                ) : (
                  <PanelLeftClose className="w-4 h-4 stroke-[1.8]" />
                )}
              </button>
              <FloatingTip
                visible={showTip('toggle')}
                label="expand"
                shortcut="⌘\"
              />
            </div>
          </div>

          {/* Search Trigger */}
          <div
            className="relative"
            onMouseEnter={() => setHoveredKey('search')}
            onMouseLeave={() => setHoveredKey(null)}
          >
            <button
              type="button"
              aria-label="全局指令与检索"
              onClick={onOpenCommandPalette}
              className={`h-9 rounded-xl flex items-center transition-colors cursor-pointer ${
                collapsed
                  ? 'w-9 mx-auto justify-center text-stone-600 dark:text-zinc-400 hover:text-stone-950 dark:hover:text-white hover:bg-stone-900/[0.06] dark:hover:bg-white/[0.08]'
                  : 'w-full px-2.5 justify-between gap-2 bg-stone-900/[0.035] dark:bg-white/[0.035] hover:bg-stone-900/[0.06] dark:hover:bg-white/[0.06] ring-1 ring-inset ring-stone-900/[0.05] dark:ring-white/[0.055] text-stone-500 dark:text-zinc-400 hover:text-stone-900 dark:hover:text-zinc-100'
              }`}
            >
              <span className="flex items-center gap-2 min-w-0">
                <Search className="w-4 h-4 stroke-[1.8] shrink-0" />
                {!collapsed && (
                  <span className="text-[12.5px] truncate">全局检索…</span>
                )}
              </span>
              {!collapsed && (
                <kbd className="font-mono-tabular text-[10px] px-1.5 py-0.5 rounded-md bg-white/70 dark:bg-white/[0.06] text-stone-500 dark:text-white/45 shrink-0">
                  ⌘K
                </kbd>
              )}
            </button>
            <FloatingTip
              visible={showTip('search')}
              label="search"
              shortcut="⌘K"
            />
          </div>

          <div className="my-1 mx-2.5 h-px bg-gradient-to-r from-transparent via-stone-900/[0.09] dark:via-white/[0.07] to-transparent" />

          {/* Section Caption (expanded only) */}
          {!collapsed && (
            <div className="px-2.5 pt-0.5 pb-0.5 text-[10.5px] font-medium tracking-[0.06em] uppercase text-stone-400 dark:text-white/32">
              空间视角
            </div>
          )}

          {/* Three Interconnected Views with Magnetic Optical Lens */}
          <div className="flex flex-col gap-1">
            {viewItems.map(({ id, label, subtitle, Icon, onClick }) => {
              const active = activeView === id;
              return (
                <div
                  key={id}
                  className="relative"
                  onMouseEnter={() => setHoveredKey(id)}
                  onMouseLeave={() => setHoveredKey(null)}
                >
                  <button
                    type="button"
                    aria-current={active ? 'page' : undefined}
                    onClick={onClick}
                    className={`relative h-9 rounded-xl flex items-center transition-colors cursor-pointer ${
                      collapsed
                        ? 'w-9 mx-auto justify-center'
                        : 'w-full px-2.5 justify-between gap-2'
                    } ${
                      active
                        ? 'text-stone-950 dark:text-[#F6F5F1]'
                        : 'text-stone-500 dark:text-zinc-400 hover:text-stone-900 dark:hover:text-zinc-100 hover:bg-stone-900/[0.045] dark:hover:bg-white/[0.05]'
                    }`}
                  >
                    {active && (
                      <motion.span
                        layoutId="sidebar-active-lens"
                        transition={LENS_SPRING}
                        className="absolute inset-0 rounded-xl sidebar-optical-lens pointer-events-none"
                      />
                    )}

                    {active && (
                      <motion.span
                        layoutId="sidebar-active-dot"
                        transition={LENS_SPRING}
                        className={`pointer-events-none absolute w-[3px] h-3.5 rounded-full bg-gradient-to-b from-[#F2A98E] to-[#D97757] shadow-[0_0_8px_rgba(232,147,115,0.65)] ${
                          collapsed ? '-left-[6px]' : 'left-1'
                        }`}
                      />
                    )}

                    <span
                      className={`relative z-10 flex items-center gap-2.5 min-w-0 ${
                        collapsed ? '' : 'pl-1'
                      }`}
                    >
                      <Icon
                        className={`w-4 h-4 shrink-0 transition-transform duration-150 ${
                          active ? 'stroke-[2]' : 'stroke-[1.7]'
                        }`}
                      />
                      {!collapsed && (
                        <span className="text-[13px] font-medium truncate">
                          {label}
                        </span>
                      )}
                    </span>

                    {!collapsed && (
                      <span
                        className={`relative z-10 text-[11px] truncate shrink-0 ${
                          active
                            ? 'text-stone-500 dark:text-white/50'
                            : 'text-stone-400 dark:text-white/30'
                        }`}
                      >
                        {subtitle}
                      </span>
                    )}
                  </button>

                  <FloatingTip
                    visible={showTip(id)}
                    label={label.toLowerCase()}
                  />
                </div>
              );
            })}
          </div>

          <div className="my-1 mx-2.5 h-px bg-gradient-to-r from-transparent via-stone-900/[0.09] dark:via-white/[0.07] to-transparent" />

          {/* Quick Workbench Section */}
          {!collapsed && (
            <div className="px-2.5 pt-0.5 pb-0.5 text-[10.5px] font-medium tracking-[0.06em] uppercase text-stone-400 dark:text-white/32">
              工作台
            </div>
          )}

          <div className="flex flex-col gap-1">
            <div
              className="relative"
              onMouseEnter={() => setHoveredKey('agent')}
              onMouseLeave={() => setHoveredKey(null)}
            >
              {(() => {
                const agentActive = activeView === 'agent';
                return (
                  <button
                    type="button"
                    aria-label="Global Agent"
                    aria-current={agentActive ? 'page' : undefined}
                    onClick={() => {
                      if (onOpenAgentPage) {
                        onOpenAgentPage();
                      } else {
                        onToggleAgentDrawer();
                      }
                    }}
                    className={`relative h-9 rounded-xl flex items-center transition-colors cursor-pointer ${
                      collapsed
                        ? 'w-9 mx-auto justify-center'
                        : 'w-full px-2.5 justify-between gap-2'
                    } ${
                      agentActive
                        ? 'text-stone-950 dark:text-[#F6F5F1]'
                        : 'text-stone-600 dark:text-zinc-400 hover:text-stone-950 dark:hover:text-white hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.06]'
                    }`}
                  >
                    {agentActive && (
                      <motion.span
                        layoutId="sidebar-active-lens"
                        transition={LENS_SPRING}
                        className="absolute inset-0 rounded-xl sidebar-optical-lens pointer-events-none"
                      />
                    )}

                    {agentActive && (
                      <motion.span
                        layoutId="sidebar-active-dot"
                        transition={LENS_SPRING}
                        className={`pointer-events-none absolute w-[3px] h-3.5 rounded-full bg-gradient-to-b from-[#F2A98E] to-[#D97757] shadow-[0_0_8px_rgba(232,147,115,0.65)] ${
                          collapsed ? '-left-[6px]' : 'left-1'
                        }`}
                      />
                    )}

                    <span
                      className={`relative z-10 flex items-center gap-2.5 min-w-0 ${
                        collapsed ? '' : 'pl-1'
                      }`}
                    >
                      <MessageSquareText
                        className={`w-4 h-4 shrink-0 ${
                          agentActive
                            ? 'stroke-[2] text-[#D97757] dark:text-[#F0A487]'
                            : 'stroke-[1.75] text-[#D97757] dark:text-[#E89373]'
                        }`}
                      />
                      {!collapsed && (
                        <span className="text-[13px] font-medium truncate">
                          Global Agent
                        </span>
                      )}
                    </span>
                    {!collapsed && (
                      <kbd className="relative z-10 font-mono-tabular text-[10px] text-stone-400 dark:text-white/35 shrink-0">
                        ⌘J
                      </kbd>
                    )}
                  </button>
                );
              })()}
              <FloatingTip
                visible={showTip('agent')}
                label="agent"
                shortcut="⌘J"
              />
            </div>

            {!collapsed && onOpenArtifactWorkspace && (
              <button
                type="button"
                onClick={onOpenArtifactWorkspace}
                className="w-full h-9 px-2.5 rounded-xl flex items-center justify-between gap-2 text-stone-600 dark:text-zinc-400 hover:text-stone-950 dark:hover:text-white hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.06] transition-colors cursor-pointer"
              >
                <span className="flex items-center gap-2.5 min-w-0">
                  <Layers className="w-4 h-4 stroke-[1.7] shrink-0" />
                  <span className="text-[13px] font-medium truncate">
                    Artifact 工作台
                  </span>
                </span>
              </button>
            )}
          </div>
        </div>

        {/* Bottom Avatar & Cascading Submenu */}
        <div ref={avatarContainerRef} className="relative px-2 flex flex-col">
          <div className="mb-2 mx-2.5 h-px bg-gradient-to-r from-transparent via-stone-900/[0.085] dark:via-white/[0.065] to-transparent" />

          <div
            className="relative"
            onMouseEnter={() => setHoveredKey('profile')}
            onMouseLeave={() => setHoveredKey(null)}
          >
            <button
              type="button"
              aria-label={`${displayName} 账户与设置菜单`}
              aria-haspopup="menu"
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen((v) => !v)}
              className={`rounded-xl flex items-center transition-all cursor-pointer ${
                collapsed
                  ? 'w-9 h-9 mx-auto justify-center'
                  : 'w-full px-2 py-1.5 justify-between gap-2 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.06]'
              }`}
            >
              <span className="flex items-center gap-2.5 min-w-0">
                <span
                  className={`w-8 h-8 rounded-full bg-gradient-to-br from-[#F2A98E] via-[#D97757] to-[#9E462A] flex items-center justify-center text-[11.5px] font-semibold text-white shrink-0 transition-all duration-150 ${
                    menuOpen
                      ? 'ring-2 ring-[#E89373]/55 scale-105'
                      : 'ring-1 ring-white/80 dark:ring-white/20 hover:scale-105'
                  } shadow-[0_6px_16px_-4px_rgba(217,119,87,0.5)]`}
                >
                  {displayInitial}
                </span>
                {!collapsed && (
                  <span className="min-w-0 text-left">
                    <span className="block text-[13px] font-medium text-stone-900 dark:text-[#F5F5F7] truncate leading-tight">
                      {displayName}
                    </span>
                    <span className="block text-[11px] text-stone-500 dark:text-white/42 truncate leading-tight mt-0.5">
                      {spaceName}
                    </span>
                  </span>
                )}
              </span>

              {!collapsed && (
                <ChevronRight
                  className={`w-3.5 h-3.5 text-stone-400 dark:text-white/35 shrink-0 transition-transform duration-150 ${
                    menuOpen ? 'rotate-90 text-stone-700 dark:text-white/75' : ''
                  }`}
                />
              )}
            </button>

            <FloatingTip visible={showTip('profile')} label="account" />
          </div>

          <AnimatePresence>
            {menuOpen && (
              <motion.div
                role="menu"
                aria-label="用户菜单"
                initial={{ opacity: 0, x: -6, scale: 0.97 }}
                animate={{ opacity: 1, x: 0, scale: 1 }}
                exit={{ opacity: 0, x: -6, scale: 0.97 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                className="absolute left-[calc(100%+14px)] bottom-0 w-60 rounded-[20px] p-1.5 sidebar-optical-menu text-left z-50"
              >
                {/* Profile Header */}
                <div className="px-2.5 py-2.5 flex items-center gap-2.5">
                  <div className="w-8 h-8 rounded-full bg-gradient-to-br from-[#F2A98E] via-[#D97757] to-[#9E462A] flex items-center justify-center text-xs font-semibold text-white shrink-0 ring-1 ring-white/30">
                    {displayInitial}
                  </div>
                  <div className="min-w-0">
                    <div className="text-[13px] font-medium text-stone-900 dark:text-[#F5F5F7] truncate leading-tight">
                      {displayName}
                    </div>
                    <div className="text-[11.5px] text-stone-500 dark:text-white/45 truncate mt-0.5 leading-tight">
                      {spaceName}
                    </div>
                  </div>
                </div>

                {projects && projects.length > 0 && onSwitchProject && (
                  <>
                    <div className="my-1 mx-2 h-px bg-stone-900/8 dark:bg-white/[0.07]" />
                    <div className="px-2.5 pt-1 pb-1 text-[10px] font-medium uppercase tracking-[0.06em] text-stone-400 dark:text-white/35">
                      切换学习空间
                    </div>
                    <div className="flex max-h-40 flex-col gap-0.5 overflow-y-auto no-scrollbar">
                      {projects.map((project) => {
                        const isCurrent = project.id === currentProjectId;
                        return (
                          <button
                            key={project.id}
                            type="button"
                            role="menuitemradio"
                            aria-checked={isCurrent}
                            onMouseEnter={() => setOpenSubmenu(null)}
                            onClick={() => {
                              closeMenu();
                              if (!isCurrent) onSwitchProject(project.id);
                            }}
                            className="w-full px-2.5 py-2 rounded-[12px] flex items-center justify-between gap-2 text-[13px] text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07] transition-colors cursor-pointer"
                          >
                            <span className="flex items-center gap-2.5 min-w-0">
                              <BookOpen className="w-4 h-4 stroke-[1.7] text-stone-500 dark:text-white/55 shrink-0" />
                              <span className="truncate">{project.name}</span>
                            </span>
                            {isCurrent && (
                              <Check className="w-3.5 h-3.5 text-stone-900 dark:text-white shrink-0" />
                            )}
                          </button>
                        );
                      })}
                    </div>
                  </>
                )}

                <div className="my-1 mx-2 h-px bg-stone-900/8 dark:bg-white/[0.07]" />

                {/* Workspace Quick Actions */}
                <div className="flex flex-col gap-0.5">
                  <button
                    type="button"
                    role="menuitem"
                    onMouseEnter={() => setOpenSubmenu(null)}
                    onClick={() => {
                      closeMenu();
                      onOpenCommandPalette();
                    }}
                    className="w-full px-2.5 py-2 rounded-[12px] flex items-center justify-between gap-2 text-[13px] text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07] transition-colors cursor-pointer"
                  >
                    <span className="flex items-center gap-2.5 min-w-0">
                      <Search className="w-4 h-4 stroke-[1.7] text-stone-500 dark:text-white/55 shrink-0" />
                      <span className="truncate">全局检索</span>
                    </span>
                    <kbd className="font-mono-tabular text-[10.5px] text-stone-400 dark:text-white/35 shrink-0">
                      ⌘K
                    </kbd>
                  </button>

                  <button
                    type="button"
                    role="menuitem"
                    onMouseEnter={() => setOpenSubmenu(null)}
                    onClick={() => {
                      closeMenu();
                      onToggleAgentDrawer();
                    }}
                    className="w-full px-2.5 py-2 rounded-[12px] flex items-center justify-between gap-2 text-[13px] text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07] transition-colors cursor-pointer"
                  >
                    <span className="flex items-center gap-2.5 min-w-0">
                      <MessageSquareText className="w-4 h-4 stroke-[1.7] text-[#D97757] shrink-0" />
                      <span className="truncate">Global Agent</span>
                    </span>
                    <kbd className="font-mono-tabular text-[10.5px] text-stone-400 dark:text-white/35 shrink-0">
                      ⌘J
                    </kbd>
                  </button>

                  {onOpenArtifactWorkspace && (
                    <button
                      type="button"
                      role="menuitem"
                      onMouseEnter={() => setOpenSubmenu(null)}
                      onClick={() => {
                        closeMenu();
                        onOpenArtifactWorkspace();
                      }}
                      className="w-full px-2.5 py-2 rounded-[12px] flex items-center justify-between gap-2 text-[13px] text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07] transition-colors cursor-pointer"
                    >
                      <span className="flex items-center gap-2.5 min-w-0">
                        <Layers className="w-4 h-4 stroke-[1.7] text-stone-500 dark:text-white/55 shrink-0" />
                        <span className="truncate">Artifact Workspace</span>
                      </span>
                    </button>
                  )}

                  {activeView === 'wandering' && onTidyDesktop && (
                    <button
                      type="button"
                      role="menuitem"
                      onMouseEnter={() => setOpenSubmenu(null)}
                      onClick={() => {
                        closeMenu();
                        onTidyDesktop();
                      }}
                      className="w-full px-2.5 py-2 rounded-[12px] flex items-center justify-between gap-2 text-[13px] text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07] transition-colors cursor-pointer"
                    >
                      <span className="flex items-center gap-2.5 min-w-0">
                        <RotateCcw className="w-4 h-4 stroke-[1.7] text-stone-500 dark:text-white/55 shrink-0" />
                        <span className="truncate">整理桌面</span>
                      </span>
                    </button>
                  )}

                  {activeView === 'notes' && onQuickSwitchNote && (
                    <button
                      type="button"
                      role="menuitem"
                      onMouseEnter={() => setOpenSubmenu(null)}
                      onClick={() => {
                        closeMenu();
                        onQuickSwitchNote();
                      }}
                      className="w-full px-2.5 py-2 rounded-[12px] flex items-center justify-between gap-2 text-[13px] text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07] transition-colors cursor-pointer"
                    >
                      <span className="flex items-center gap-2.5 min-w-0">
                        <Command className="w-4 h-4 stroke-[1.7] text-stone-500 dark:text-white/55 shrink-0" />
                        <span className="truncate">快速切换笔记</span>
                      </span>
                      <kbd className="font-mono-tabular text-[10.5px] text-stone-400 dark:text-white/35 shrink-0">
                        ⌘O
                      </kbd>
                    </button>
                  )}
                </div>

                <div className="my-1 mx-2 h-px bg-stone-900/8 dark:bg-white/[0.07]" />

                {/* Cascading Submenus */}
                <div className="flex flex-col gap-0.5">
                  {/* Theme Submenu */}
                  <div
                    className="relative"
                    onMouseEnter={() => setOpenSubmenu('theme')}
                  >
                    <button
                      type="button"
                      role="menuitem"
                      aria-haspopup="menu"
                      aria-expanded={openSubmenu === 'theme'}
                      onClick={() =>
                        setOpenSubmenu((cur) => (cur === 'theme' ? null : 'theme'))
                      }
                      className={`w-full px-2.5 py-2 rounded-[12px] flex items-center justify-between gap-2 text-[13px] transition-colors cursor-pointer ${
                        openSubmenu === 'theme'
                          ? 'bg-stone-900/[0.06] dark:bg-white/[0.08] text-stone-950 dark:text-white'
                          : 'text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07]'
                      }`}
                    >
                      <span className="flex items-center gap-2.5 min-w-0">
                        {theme === 'dark' ? (
                          <Moon className="w-4 h-4 stroke-[1.7] text-stone-500 dark:text-white/55 shrink-0" />
                        ) : (
                          <Sun className="w-4 h-4 stroke-[1.7] text-stone-500 dark:text-white/55 shrink-0" />
                        )}
                        <span className="truncate">界面色调</span>
                      </span>
                      <span className="flex items-center gap-1 text-[12px] text-stone-400 dark:text-white/40 shrink-0">
                        <span>{theme === 'dark' ? '暗曜' : '纸页'}</span>
                        <ChevronRight className="w-3.5 h-3.5" />
                      </span>
                    </button>

                    <AnimatePresence>
                      {openSubmenu === 'theme' && (
                        <motion.div
                          role="menu"
                          aria-label="界面色调子菜单"
                          initial={{ opacity: 0, x: -4, scale: 0.97 }}
                          animate={{ opacity: 1, x: 0, scale: 1 }}
                          exit={{ opacity: 0, x: -4, scale: 0.97 }}
                          transition={{ duration: 0.14, ease: [0.16, 1, 0.3, 1] }}
                          className="absolute left-[calc(100%+8px)] bottom-0 w-44 rounded-[16px] p-1.5 sidebar-optical-menu z-50"
                        >
                          {(
                            [
                              { id: 'dark', label: 'Obsidian 暗曜', Icon: Moon },
                              { id: 'light', label: 'Vellum 纸页', Icon: Sun },
                            ] as const
                          ).map(({ id, label, Icon }) => {
                            const active = theme === id;
                            return (
                              <button
                                key={id}
                                type="button"
                                role="menuitemradio"
                                aria-checked={active}
                                onClick={() => onChangeTheme(id)}
                                className="w-full px-2.5 py-2 rounded-[10px] flex items-center justify-between gap-2 text-[13px] text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07] transition-colors cursor-pointer"
                              >
                                <span className="flex items-center gap-2 whitespace-nowrap">
                                  <Icon className="w-3.5 h-3.5 stroke-[1.7] text-stone-500 dark:text-white/55 shrink-0" />
                                  <span>{label}</span>
                                </span>
                                {active && (
                                  <Check className="w-3.5 h-3.5 text-stone-900 dark:text-white shrink-0" />
                                )}
                              </button>
                            );
                          })}
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </div>

                  {/* Desktop Visual Style Submenu */}
                  <div
                    className="relative"
                    onMouseEnter={() => setOpenSubmenu('scheme')}
                  >
                    <button
                      type="button"
                      role="menuitem"
                      aria-haspopup="menu"
                      aria-expanded={openSubmenu === 'scheme'}
                      onClick={() =>
                        setOpenSubmenu((cur) => (cur === 'scheme' ? null : 'scheme'))
                      }
                      className={`w-full px-2.5 py-2 rounded-[12px] flex items-center justify-between gap-2 text-[13px] transition-colors cursor-pointer ${
                        openSubmenu === 'scheme'
                          ? 'bg-stone-900/[0.06] dark:bg-white/[0.08] text-stone-950 dark:text-white'
                          : 'text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07]'
                      }`}
                    >
                      <span className="flex items-center gap-2.5 min-w-0">
                        <Palette className="w-4 h-4 stroke-[1.7] text-stone-500 dark:text-white/55 shrink-0" />
                        <span className="truncate">桌面视觉风格</span>
                      </span>
                      <span className="flex items-center gap-1 text-[12px] text-stone-400 dark:text-white/40 shrink-0">
                        <span>{scheme === 'blocks' ? '色卡' : '插画'}</span>
                        <ChevronRight className="w-3.5 h-3.5" />
                      </span>
                    </button>

                    <AnimatePresence>
                      {openSubmenu === 'scheme' && (
                        <motion.div
                          role="menu"
                          aria-label="桌面视觉风格子菜单"
                          initial={{ opacity: 0, x: -4, scale: 0.97 }}
                          animate={{ opacity: 1, x: 0, scale: 1 }}
                          exit={{ opacity: 0, x: -4, scale: 0.97 }}
                          transition={{ duration: 0.14, ease: [0.16, 1, 0.3, 1] }}
                          className="absolute left-[calc(100%+8px)] bottom-0 w-44 rounded-[16px] p-1.5 sidebar-optical-menu z-50"
                        >
                          {(
                            [
                              { id: 'blocks', label: '矿物色卡' },
                              { id: 'gouache', label: 'WAX 插画' },
                            ] as const
                          ).map(({ id, label }) => {
                            const active = scheme === id;
                            return (
                              <button
                                key={id}
                                type="button"
                                role="menuitemradio"
                                aria-checked={active}
                                onClick={() => onChangeScheme(id)}
                                className="w-full px-2.5 py-2 rounded-[10px] flex items-center justify-between gap-2 text-[13px] text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07] transition-colors cursor-pointer"
                              >
                                <span className="flex items-center gap-2 whitespace-nowrap">
                                  <span
                                    className={`w-2.5 h-2.5 rounded-full shrink-0 ${
                                      id === 'blocks'
                                        ? 'bg-[#D97757]'
                                        : 'bg-gradient-to-br from-[#D97757] to-[#60A5FA]'
                                    }`}
                                  />
                                  <span>{label}</span>
                                </span>
                                {active && (
                                  <Check className="w-3.5 h-3.5 text-stone-900 dark:text-white shrink-0" />
                                )}
                              </button>
                            );
                          })}
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </div>

                  {/* Agent Tone Submenu */}
                  <div
                    className="relative"
                    onMouseEnter={() => setOpenSubmenu('tone')}
                  >
                    <button
                      type="button"
                      role="menuitem"
                      aria-haspopup="menu"
                      aria-expanded={openSubmenu === 'tone'}
                      onClick={() =>
                        setOpenSubmenu((cur) => (cur === 'tone' ? null : 'tone'))
                      }
                      className={`w-full px-2.5 py-2 rounded-[12px] flex items-center justify-between gap-2 text-[13px] transition-colors cursor-pointer ${
                        openSubmenu === 'tone'
                          ? 'bg-stone-900/[0.06] dark:bg-white/[0.08] text-stone-950 dark:text-white'
                          : 'text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07]'
                      }`}
                    >
                      <span className="flex items-center gap-2.5 min-w-0">
                        <Sparkles className="w-4 h-4 stroke-[1.7] text-stone-500 dark:text-white/55 shrink-0" />
                        <span className="truncate">同伴语气</span>
                      </span>
                      <span className="flex items-center gap-1 text-[12px] text-stone-400 dark:text-white/40 shrink-0">
                        <span>{agentTone === 'poetic' ? '诗意' : '克制'}</span>
                        <ChevronRight className="w-3.5 h-3.5" />
                      </span>
                    </button>

                    <AnimatePresence>
                      {openSubmenu === 'tone' && (
                        <motion.div
                          role="menu"
                          aria-label="同伴语气子菜单"
                          initial={{ opacity: 0, x: -4, scale: 0.97 }}
                          animate={{ opacity: 1, x: 0, scale: 1 }}
                          exit={{ opacity: 0, x: -4, scale: 0.97 }}
                          transition={{ duration: 0.14, ease: [0.16, 1, 0.3, 1] }}
                          className="absolute left-[calc(100%+8px)] bottom-0 w-44 rounded-[16px] p-1.5 sidebar-optical-menu z-50"
                        >
                          {(
                            [
                              { id: 'poetic', label: '诗意漫游' },
                              { id: 'crisp', label: '克制聚焦' },
                            ] as const
                          ).map(({ id, label }) => {
                            const active = agentTone === id;
                            return (
                              <button
                                key={id}
                                type="button"
                                role="menuitemradio"
                                aria-checked={active}
                                onClick={() => onChangeAgentTone(id)}
                                className="w-full px-2.5 py-2 rounded-[10px] flex items-center justify-between gap-2 text-[13px] text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07] transition-colors cursor-pointer"
                              >
                                <span className="whitespace-nowrap">{label}</span>
                                {active && (
                                  <Check className="w-3.5 h-3.5 text-stone-900 dark:text-white shrink-0" />
                                )}
                              </button>
                            );
                          })}
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </div>

                  <div className="my-1 mx-2 h-px bg-stone-900/8 dark:bg-white/[0.07]" />

                  {onOpenClassicWorkspace && (
                    <button
                      type="button"
                      role="menuitem"
                      onMouseEnter={() => setOpenSubmenu(null)}
                      onClick={() => {
                        closeMenu();
                        onOpenClassicWorkspace();
                      }}
                      className="w-full px-2.5 py-2 rounded-[12px] flex items-center gap-2.5 text-[13px] text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07] transition-colors cursor-pointer"
                    >
                      <ArrowLeft className="w-4 h-4 stroke-[1.7] text-stone-500 dark:text-white/55 shrink-0" />
                      <span className="truncate">返回经典工作台</span>
                    </button>
                  )}

                  {onSignOut && (
                    <button
                      type="button"
                      role="menuitem"
                      onMouseEnter={() => setOpenSubmenu(null)}
                      onClick={() => {
                        closeMenu();
                        onSignOut();
                      }}
                      className="w-full px-2.5 py-2 rounded-[12px] flex items-center gap-2.5 text-[13px] text-stone-800 dark:text-white/86 hover:bg-stone-900/[0.05] dark:hover:bg-white/[0.07] transition-colors cursor-pointer"
                    >
                      <LogOut className="w-4 h-4 stroke-[1.7] text-stone-500 dark:text-white/55 shrink-0" />
                      <span className="truncate">退出登录</span>
                    </button>
                  )}
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>
    </aside>
  );
};
