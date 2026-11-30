import { Suspense } from 'react'
import { ChevronRight } from 'lucide-react'
import { Link, useRoutes, type RouteObject } from 'react-router-dom'

import { ArchiveIndexPage } from './ArchiveIndexPage'
import { ARCHIVE_ENTRIES, type ArchiveEntry } from './archiveEntries'

// 存档的页面上方加一行：说明这是哪一天存的档，并能回到档案首页。下面是原样的调试页。
function ArchivedPage({ entry }: { entry: ArchiveEntry }) {
  return (
    <div className="flex h-full flex-col gap-2">
      <nav
        aria-label="档案"
        className="flex h-7 shrink-0 items-center gap-1 px-1 text-xs text-zinc-500"
      >
        <Link
          to="/archive"
          className="rounded-sm outline-none transition-colors hover:text-zinc-900 focus-visible:ring-2 focus-visible:ring-zinc-300"
        >
          设计档案
        </Link>
        <ChevronRight className="size-3 text-zinc-400" />
        <span className="font-medium text-zinc-800">{entry.title}</span>
        <span className="ml-2 tabular-nums">
          存档于 {entry.archivedOn}，原 {entry.formerRoute}
        </span>
      </nav>
      <div className="min-h-0 flex-1">
        <Suspense fallback={null}>
          <entry.Page />
        </Suspense>
      </div>
    </div>
  )
}

const routes: RouteObject[] = [
  { index: true, element: <ArchiveIndexPage /> },
  ...ARCHIVE_ENTRIES.map((entry) => ({
    path: entry.id,
    element: <ArchivedPage entry={entry} />,
  })),
]

// 档案的路由，挂在 /archive/* 下面。只在开发环境注册（见 pages/AppRouter.tsx），
// 整个 archive/ 目录按需加载，不进正式的构建产物。
export default function ArchiveRouter() {
  return useRoutes(routes)
}
