import { ChevronRight } from 'lucide-react'
import { Link } from 'react-router-dom'

import { ARCHIVE_ENTRIES } from './archiveEntries'

// 档案首页：列出存过档的组件，点进去是它定稿那天的调试页。
export function ArchiveIndexPage() {
  return (
    <div className="h-full overflow-y-auto rounded-md border border-zinc-200/80 bg-zinc-50">
      <div className="mx-auto flex w-full max-w-[44rem] flex-col gap-6 px-6 py-12">
        <header className="flex flex-col gap-1">
          <h1 className="text-xl font-semibold tracking-tight text-zinc-900">设计档案</h1>
          <p className="text-sm text-zinc-500">
            每个组件定稿时的调试页，连同当时所有的候选方案。只在开发环境里能打开，内容不再更新。
          </p>
        </header>
        <ul className="flex flex-col gap-1">
          {ARCHIVE_ENTRIES.map((entry) => (
            <li key={entry.id}>
              <Link
                to={entry.id}
                className="flex items-center gap-3 rounded-lg px-3 py-2.5 outline-none transition-colors hover:bg-black/[0.045] focus-visible:ring-2 focus-visible:ring-zinc-300"
              >
                <span className="min-w-0 flex-1 text-[15px] font-medium text-zinc-900">
                  {entry.title}
                </span>
                <span className="text-[13px] text-zinc-500 tabular-nums">{entry.archivedOn}</span>
                <ChevronRight className="size-4 text-zinc-400" />
              </Link>
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}
