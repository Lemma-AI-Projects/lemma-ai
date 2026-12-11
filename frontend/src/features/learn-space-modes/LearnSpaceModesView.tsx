import { MODE_TABS, type LearnSpaceMode } from './learnSpaceModes'

interface LearnSpaceModesViewProps {
  mode: LearnSpaceMode
  onModeChange: (mode: LearnSpaceMode) => void
}

const PLACEHOLDER =
  'flex items-center justify-center rounded-xl border border-dashed border-zinc-200 bg-zinc-50 text-xs text-zinc-400'

/**
 * 三视角切换的**纯骨架**。
 *
 * 只做两件事：切模式、让每一屏有可指认的占位块。
 * 不做 Grid 三导向、不做 Canvas 节点语义、不做漫游组块交互 ——
 * 那些按 docs/design/learn-space-design-draft.md 的 P1/P3/P4 单独写。
 *
 * 颜色只用产品自己的 zinc；amber 留给真正的信号，这里没有信号。
 */
function ModeBody({ mode }: { mode: LearnSpaceMode }) {
  if (mode === 'grid') {
    return (
      <div className="grid grid-cols-1 gap-4 md:grid-cols-6" data-skeleton="grid">
        <div className={`${PLACEHOLDER} h-44 md:col-span-4`}>模块 A</div>
        <div className={`${PLACEHOLDER} h-44 md:col-span-2`}>模块 B</div>
        <div className={`${PLACEHOLDER} h-28 md:col-span-2`}>模块 C</div>
        <div className={`${PLACEHOLDER} h-28 md:col-span-2`}>模块 D</div>
        <div className={`${PLACEHOLDER} h-28 md:col-span-2`}>模块 E</div>
      </div>
    )
  }

  if (mode === 'canvas') {
    return (
      <div
        className="relative h-[440px] overflow-hidden rounded-xl border border-zinc-200 bg-zinc-50"
        data-skeleton="canvas"
      >
        <div className="absolute left-[34%] top-[34%] h-px w-[28%] -rotate-12 bg-zinc-200" />
        <div className="absolute left-[30%] top-[62%] h-px w-[24%] rotate-6 bg-zinc-200" />
        <div className={`${PLACEHOLDER} absolute left-[8%] top-[12%] h-24 w-40`}>节点</div>
        <div className={`${PLACEHOLDER} absolute left-[58%] top-[30%] h-28 w-48`}>节点</div>
        <div className={`${PLACEHOLDER} absolute left-[18%] top-[66%] h-20 w-36`}>节点</div>
      </div>
    )
  }

  return (
    <div className="grid h-[440px] grid-cols-1 gap-4 sm:grid-cols-3 sm:grid-rows-2" data-skeleton="wandering">
      <div className={`${PLACEHOLDER} h-[180px] sm:col-span-2 sm:row-span-2 sm:h-auto`}>主组块</div>
      <div className={PLACEHOLDER}>组块</div>
      <div className={PLACEHOLDER}>组块</div>
    </div>
  )
}

export function LearnSpaceModesView({ mode, onModeChange }: LearnSpaceModesViewProps) {
  const active = MODE_TABS.find((tab) => tab.key === mode) ?? MODE_TABS[0]

  return (
    <div className="min-h-screen bg-white text-zinc-950">
      <header className="border-b border-zinc-200 px-8 py-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-lg font-semibold tracking-tight">Learn Space · 三视角骨架</h1>
            <p className="mt-1 text-xs text-zinc-500">网格看现在 · 画布看怎么走到现在 · 漫游继续前进</p>
          </div>

          <div className="flex items-center gap-3">
            <span className="hidden text-[11px] text-zinc-400 sm:inline">原型 · 未接数据</span>
            <div
              role="tablist"
              aria-label="Learn Space 模式"
              className="inline-flex items-center gap-0.5 rounded-full border border-zinc-200 bg-zinc-50 p-1"
            >
              {MODE_TABS.map((tab) => {
                const selected = tab.key === mode
                return (
                  <button
                    key={tab.key}
                    id={`tab-${tab.key}`}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    aria-controls="learn-space-mode-panel"
                    data-mode-tab={tab.key}
                    onClick={() => onModeChange(tab.key)}
                    className={`rounded-full px-3 py-1.5 text-xs transition-colors ${
                      selected ? 'bg-zinc-900 text-white' : 'text-zinc-600 hover:bg-white'
                    }`}
                  >
                    {tab.label}
                  </button>
                )
              })}
            </div>
          </div>
        </div>
      </header>

      <main className="px-8 py-6">
        <section
          id="learn-space-mode-panel"
          role="tabpanel"
          aria-labelledby={`tab-${active.key}`}
          data-mode-panel={active.key}
          className="rounded-2xl border border-zinc-200 bg-white p-6"
        >
          <div className="mb-5 flex items-baseline justify-between border-b border-zinc-100 pb-4">
            <div>
              <h2 className="text-base font-medium">
                {active.label} · {active.en}
              </h2>
              <p className="mt-1 text-xs text-zinc-500">{active.role}</p>
            </div>
            <span className="text-[11px] text-zinc-400">只占位，不承载内容</span>
          </div>

          <ModeBody mode={active.key} />
        </section>

        <p className="mt-4 text-[11px] text-zinc-400">
          切换只改当前模式；URL 参数 ?mode=grid|canvas|wandering 可复现任一状态。
        </p>
      </main>
    </div>
  )
}
