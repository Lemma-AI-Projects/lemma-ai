import React, { useEffect, useMemo, useRef, useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { FileText, Folder, Image as ImageIcon, MessageCircle, X } from 'lucide-react';

import type { LearnSpaceView } from '../types';

export type SearchCategory = 'all' | 'chat' | 'image' | 'doc' | 'project';

export interface CommandPaletteItem {
  id: string;
  category: Exclude<SearchCategory, 'all'>;
  title: string;
  snippet: string;
  searchText: string;
  dateLabel: string;
  action: () => void;
}

interface CommandPaletteModalProps {
  open: boolean;
  onClose: () => void;
  /**
   * 来自真实后端数据的检索条目（对话、资料、笔记、画布节点……）。
   * 组件自身只追加「视图切换」这类纯导航命令，不内置任何演示数据。
   */
  items: CommandPaletteItem[];
  onSwitchView: (view: LearnSpaceView) => void;
}

const FILTER_TABS: { id: SearchCategory; label: string }[] = [
  { id: 'all', label: '全部' },
  { id: 'chat', label: '聊天' },
  { id: 'image', label: '图像' },
  { id: 'doc', label: '文档' },
  { id: 'project', label: '项目' },
];

/** Clean Markdown syntax characters into calm single-line prose for search previews */
export function stripMarkdownForSearch(raw: string): string {
  return raw
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/^#+\s*/gm, '')
    .replace(/\[\[([^\]|#]+)(?:[|#][^\]]*)?\]\]/g, '$1')
    .replace(/[`*_~>=-]{1,}/g, ' ')
    .replace(/\[[x\s]\]/gi, '')
    .replace(/\s+/g, ' ')
    .trim();
}

/** Build a compact snippet centered around the first match occurrence */
function buildMatchedSnippet(
  preferredSnippet: string,
  fullText: string,
  query: string
): string {
  const q = query.trim().toLowerCase();
  if (!q) return preferredSnippet;

  const prefIdx = preferredSnippet.toLowerCase().indexOf(q);
  if (prefIdx !== -1) {
    if (prefIdx <= 34) return preferredSnippet;
    const start = Math.max(0, prefIdx - 18);
    return `...${preferredSnippet.slice(start)}`;
  }

  const fullIdx = fullText.toLowerCase().indexOf(q);
  if (fullIdx === -1) return preferredSnippet;

  const start = Math.max(0, fullIdx - 18);
  const end = Math.min(fullText.length, fullIdx + q.length + 52);
  const prefix = start > 0 ? '...' : '';
  const suffix = end < fullText.length ? '...' : '';
  return `${prefix}${fullText.slice(start, end).trim()}${suffix}`;
}

/** Highlight matching query terms in crisp high-contrast ink */
function renderHighlightedText(
  text: string,
  query: string,
  isTitle?: boolean
): React.ReactNode {
  const trimmed = query.trim();
  if (!trimmed) return text;

  const lowerText = text.toLowerCase();
  const lowerQuery = trimmed.toLowerCase();
  const parts: React.ReactNode[] = [];
  let cursor = 0;

  while (cursor < text.length) {
    const idx = lowerText.indexOf(lowerQuery, cursor);
    if (idx === -1) {
      parts.push(text.slice(cursor));
      break;
    }
    if (idx > cursor) {
      parts.push(text.slice(cursor, idx));
    }
    const match = text.slice(idx, idx + trimmed.length);
    parts.push(
      <span
        key={`${idx}-${cursor}`}
        className={
          isTitle
            ? 'text-stone-950 dark:text-white underline decoration-stone-400/50 dark:decoration-white/35 underline-offset-2'
            : 'text-stone-900 dark:text-white/92 font-medium'
        }
      >
        {match}
      </span>
    );
    cursor = idx + trimmed.length;
  }

  return parts;
}

export const CommandPaletteModal: React.FC<CommandPaletteModalProps> = ({
  open,
  onClose,
  items,
  onSwitchView,
}) => {
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState<SearchCategory>('all');
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const listRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (open) {
      setQuery('');
      setCategory('all');
      setActiveIndex(0);
      window.setTimeout(() => inputRef.current?.focus(), 30);
    }
  }, [open]);

  const viewCommands = useMemo<CommandPaletteItem[]>(
    () => [
      {
        id: 'cmd-view-wandering',
        category: 'project',
        title: 'Wandering Mode 漫游桌面',
        snippet: '自由拖拽色块、触发物理碰撞与灵感漫游',
        searchText: 'Wandering Mode 漫游桌面 空间探索',
        dateLabel: '视图',
        action: () => onSwitchView('wandering'),
      },
      {
        id: 'cmd-view-grid',
        category: 'project',
        title: 'Grid View 空间概览',
        snippet: '目标聚焦、跨领域探索、思考沉淀与资料库',
        searchText: 'Grid View 网格 空间概览 资料库',
        dateLabel: '视图',
        action: () => onSwitchView('grid'),
      },
      {
        id: 'cmd-view-notes',
        category: 'project',
        title: 'Notes 双向笔记工作室',
        snippet: 'Markdown 双链笔记、反链索引与知识卡片',
        searchText: 'Notes Studio 双向笔记 Markdown 双链',
        dateLabel: '视图',
        action: () => onSwitchView('notes'),
      },
      {
        id: 'cmd-view-canvas',
        category: 'project',
        title: 'Canvas View 认知轨迹',
        snippet: '跨学科概念演化与思维关联图谱',
        searchText: 'Canvas View 认知轨迹 图谱 演化',
        dateLabel: '视图',
        action: () => onSwitchView('canvas'),
      },
      {
        id: 'cmd-view-agent',
        category: 'project',
        title: 'Global Agent 对话',
        snippet: '与真实空间上下文流式对话并核对 Agent Context',
        searchText: 'Global Agent 对话 智能体 流式',
        dateLabel: '视图',
        action: () => onSwitchView('agent'),
      },
    ],
    [onSwitchView]
  );

  const allEntries = useMemo<CommandPaletteItem[]>(
    () => [...items, ...viewCommands],
    [items, viewCommands]
  );

  const filtered = useMemo(() => {
    const byCategory =
      category === 'all'
        ? allEntries
        : allEntries.filter((item) => item.category === category);

    const q = query.trim().toLowerCase();
    if (!q) return byCategory.slice(0, 12);

    return byCategory
      .filter((item) => item.searchText.toLowerCase().includes(q))
      .slice(0, 18);
  }, [allEntries, category, query]);

  useEffect(() => {
    setActiveIndex(0);
  }, [category, query]);

  useEffect(() => {
    const el = listRef.current?.querySelector<HTMLElement>(
      `[data-search-idx="${activeIndex}"]`
    );
    el?.scrollIntoView({ block: 'nearest' });
  }, [activeIndex]);

  const renderCategoryIcon = (cat: CommandPaletteItem['category']) => {
    const cls = 'w-[18px] h-[18px] stroke-[1.6] text-stone-500 dark:text-white/68 shrink-0';
    switch (cat) {
      case 'chat':
        return <MessageCircle className={cls} />;
      case 'image':
        return <ImageIcon className={cls} />;
      case 'doc':
        return <FileText className={cls} />;
      case 'project':
        return <Folder className={cls} />;
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      setActiveIndex((i) => Math.min(Math.max(0, filtered.length - 1), i + 1));
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      setActiveIndex((i) => Math.max(0, i - 1));
    } else if (e.key === 'Enter') {
      e.preventDefault();
      const chosen = filtered[activeIndex];
      if (chosen) {
        chosen.action();
        onClose();
      }
    } else if (e.key === 'Escape') {
      e.preventDefault();
      onClose();
    }
  };

  return (
    <AnimatePresence>
      {open && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
          onClick={onClose}
          className="fixed inset-0 z-50 bg-stone-950/28 dark:bg-black/68 backdrop-blur-[6px] flex items-start justify-center pt-[12vh] px-4"
        >
          <motion.div
            role="dialog"
            aria-modal="true"
            aria-label="全局搜索"
            initial={{ opacity: 0, y: -10, scale: 0.985 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -8, scale: 0.985 }}
            transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
            onClick={(e) => e.stopPropagation()}
            className="w-full max-w-[680px] rounded-[24px] bg-white/96 dark:bg-[#121213] border border-stone-900/10 dark:border-white/[0.08] shadow-[0_28px_72px_-16px_rgba(0,0,0,0.22)] dark:shadow-[0_32px_80px_-14px_rgba(0,0,0,0.72)] overflow-hidden"
          >
            {/* Top Query Row */}
            <div className="px-6 pt-5 pb-3.5 flex items-center gap-4">
              <input
                ref={inputRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                onKeyDown={handleKeyDown}
                placeholder="搜索对话、笔记、文档或项目..."
                className="flex-1 min-w-0 bg-transparent text-[17px] leading-snug tracking-[0.005em] text-stone-900 dark:text-[#F5F5F7] placeholder:text-stone-400 dark:placeholder:text-white/30 focus:outline-none"
              />

              <div className="flex items-center gap-3.5 shrink-0">
                {query.length > 0 && (
                  <>
                    <button
                      type="button"
                      onClick={() => {
                        setQuery('');
                        inputRef.current?.focus();
                      }}
                      className="text-[13.5px] font-medium text-stone-600 hover:text-stone-950 dark:text-white/68 dark:hover:text-white transition-colors whitespace-nowrap"
                    >
                      清除
                    </button>
                    <span
                      aria-hidden="true"
                      className="h-4 w-px bg-stone-900/12 dark:bg-white/[0.14]"
                    />
                  </>
                )}
                <button
                  type="button"
                  aria-label="关闭搜索"
                  onClick={onClose}
                  className="p-1 -mr-1 rounded-full text-stone-500 hover:text-stone-900 dark:text-white/58 dark:hover:text-white transition-colors"
                >
                  <X className="w-[18px] h-[18px] stroke-[1.75]" />
                </button>
              </div>
            </div>

            {/* Category Filter Tabs */}
            <div
              role="tablist"
              aria-label="搜索分类"
              className="px-5 pb-3.5 flex items-center gap-1.5 overflow-x-auto no-scrollbar"
            >
              {FILTER_TABS.map((tab) => {
                const active = category === tab.id;
                return (
                  <button
                    key={tab.id}
                    type="button"
                    role="tab"
                    aria-selected={active}
                    onClick={() => {
                      setCategory(tab.id);
                      inputRef.current?.focus();
                    }}
                    className={`rounded-full px-3.5 py-1.5 text-[13px] font-medium whitespace-nowrap shrink-0 transition-colors ${
                      active
                        ? 'bg-stone-900/[0.08] text-stone-950 dark:bg-white/[0.11] dark:text-[#F5F5F7]'
                        : 'text-stone-500 hover:text-stone-900 hover:bg-stone-900/[0.04] dark:text-white/46 dark:hover:text-white/85 dark:hover:bg-white/[0.05]'
                    }`}
                  >
                    {tab.label}
                  </button>
                );
              })}
            </div>

            {/* Results List */}
            <div
              ref={listRef}
              className="px-3 pb-4 max-h-[380px] min-h-[168px] overflow-y-auto"
            >
              {filtered.length > 0 ? (
                <div className="flex flex-col gap-0.5">
                  {filtered.map((item, idx) => {
                    const selected = idx === activeIndex;
                    const displaySnippet = buildMatchedSnippet(
                      item.snippet,
                      item.searchText,
                      query
                    );
                    return (
                      <button
                        key={item.id}
                        type="button"
                        data-search-idx={idx}
                        onMouseEnter={() => setActiveIndex(idx)}
                        onClick={() => {
                          item.action();
                          onClose();
                        }}
                        className={`w-full text-left px-3.5 py-3 rounded-[14px] flex items-center gap-3.5 transition-colors duration-150 ${
                          selected
                            ? 'bg-stone-900/[0.06] dark:bg-white/[0.09]'
                            : 'bg-transparent hover:bg-stone-900/[0.04] dark:hover:bg-white/[0.05]'
                        }`}
                      >
                        {renderCategoryIcon(item.category)}

                        <div className="flex-1 min-w-0">
                          <div className="text-[14.5px] font-medium leading-[1.35] text-stone-900 dark:text-[#F2F2F4] truncate">
                            {renderHighlightedText(item.title, query, true)}
                          </div>
                          <div className="mt-0.5 text-[13px] leading-[1.4] text-stone-500 dark:text-white/44 truncate">
                            {renderHighlightedText(displaySnippet, query, false)}
                          </div>
                        </div>

                        <span className="text-[12.5px] text-stone-400 dark:text-white/38 tabular-nums whitespace-nowrap shrink-0 self-start pt-0.5">
                          {item.dateLabel}
                        </span>
                      </button>
                    );
                  })}
                </div>
              ) : (
                <div className="py-12 text-center text-[13.5px] text-stone-400 dark:text-white/42">
                  {query.trim()
                    ? `未找到与“${query.trim()}”相关的内容`
                    : '还没有可检索的内容'}
                </div>
              )}
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
};
