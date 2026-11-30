import { useEffect, useLayoutEffect, useRef } from 'react'

// 课表和日程两个视图之间的转场：切换视图时，每节课的小环从它在上一个视图里的位置，
// 按课表顺序飞到它在下一个视图里的位置。
//
// 它只是「换视图」的方式，说的是「同一批课，换了一种排法」，不代表任何进度：
// - 不挡任何东西：卡片的标题、按钮都不等它；飞到一半再切视图，就从头换一段新的；
// - 飞的是临时盖在页面上的一份拷贝，真正的小环在拷贝落地之前先藏着；
// - 收在没展开的单元里的课，拷贝从那个单元的位置淡出来（或者淡进去）；
// - 系统设置了「减少动态效果」时不飞，直接换。
//
// 起点和终点都是换完视图之后现量的，所以两个视图不显示时也要保持排版（不能用 display: none，
// 见 FLIGHT_PANE_HIDDEN_CLASS_NAME）。这样课表再显示时也不会把每一行从头长一遍。

/** 能参与转场的两个视图。 */
export type FlightPane = 'syllabus' | 'schedule'

/**
 * 参与转场的视图不显示时用的样式：看不见、不占高度、点不到，但里面照常排版，
 * 而且和显示时在同一个位置（要求外面那一层是 relative）。
 */
export const FLIGHT_PANE_HIDDEN_CLASS_NAME =
  'invisible absolute inset-x-0 top-0 h-0 overflow-hidden'

/** 一节课的小环在某个视图里的位置（相对转场的容器）。 */
interface Spot {
  x: number
  y: number
  /** 是不是看得见（收起的单元里的课看不见）。 */
  visible: boolean
  color: string
  element: HTMLElement
}

/** 一个小环飞多久。 */
const FLIGHT_MS = 380
/** 第一个和最后一个出发的时间差最多这么久；课再多也不会更久。 */
const STAGGER_TOTAL_MS = 240
/** 相邻两个出发的时间差最多这么久。 */
const MAX_STAGGER_MS = 28
const EASING = 'cubic-bezier(0.22, 1, 0.36, 1)'

function prefersReducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

function isFlightPane(view: string): view is FlightPane {
  return view === 'syllabus' || view === 'schedule'
}

/** 一个视图里每节课的小环：[课的编号, 元素]。 */
function findMarkers(root: HTMLElement, pane: FlightPane): [string, HTMLElement][] {
  const markers: [string, HTMLElement][] = []
  if (pane === 'schedule') {
    // 日历里的小环自己带着课的编号。
    for (const element of root.querySelectorAll<HTMLElement>('[data-flight-id]')) {
      markers.push([element.dataset.flightId ?? '', element])
    }
    return markers
  }
  // 课表里每节课那一块的第一个子元素，就是标题前的小环。
  for (const block of root.querySelectorAll<HTMLElement>('[data-lesson-id]')) {
    const marker = block.firstElementChild
    if (marker instanceof HTMLElement) {
      markers.push([block.dataset.lessonId ?? '', marker])
    }
  }
  return markers
}

/**
 * 这个小环在它的视图里是不是露在外面：往上看每一层会裁掉内容的容器，小环的中心都得在里面。
 * 收起的单元高度是 0，里面的小环就不算露着。
 *
 * 看的是此刻实际的尺寸，不看「是否收起」的标记：课程刚就绪的那一下，单元的收展状态已经换了，
 * 但过渡才刚开始，画面上还是换之前的样子，起点要按画面上的算。
 */
function isShown(element: HTMLElement, root: HTMLElement): boolean {
  const rect = element.getBoundingClientRect()
  const x = rect.left + rect.width / 2
  const y = rect.top + rect.height / 2
  for (
    let ancestor = element.parentElement;
    ancestor && ancestor !== root;
    ancestor = ancestor.parentElement
  ) {
    if (getComputedStyle(ancestor).overflowY === 'visible') {
      continue
    }
    const box = ancestor.getBoundingClientRect()
    if (x < box.left || x > box.right || y < box.top || y > box.bottom) {
      return false
    }
  }
  return true
}

/** 量出某个视图里每个小环现在在哪（这个视图不显示时也量得到）。 */
function measurePane(container: HTMLElement, pane: FlightPane): Map<string, Spot> {
  const spots = new Map<string, Spot>()
  const root = container.querySelector<HTMLElement>(`[data-flight-pane="${pane}"]`)
  if (!root) {
    return spots
  }
  const origin = container.getBoundingClientRect()
  for (const [id, element] of findMarkers(root, pane)) {
    const rect = element.getBoundingClientRect()
    spots.set(id, {
      x: rect.left - origin.left,
      y: rect.top - origin.top,
      visible: isShown(element, root),
      color: getComputedStyle(element.querySelector('svg') ?? element).color,
      element,
    })
  }
  return spots
}

/** 让每节课的小环从 `from` 里的位置飞到 `to` 里的位置。返回一个函数，调用它就立刻停下并收拾干净。 */
function fly(
  container: HTMLElement,
  from: ReadonlyMap<string, Spot>,
  to: ReadonlyMap<string, Spot>,
  lessonIds: readonly string[]
): () => void {
  const origin = container.getBoundingClientRect()
  const overlay = document.createElement('div')
  overlay.setAttribute('aria-hidden', 'true')
  overlay.style.cssText =
    'position:fixed;inset:0;z-index:50;overflow:hidden;pointer-events:none'
  document.body.appendChild(overlay)

  const flights = lessonIds.flatMap((id) => {
    const start = from.get(id)
    const end = to.get(id)
    // 两头都看不见的课不用飞。
    return start && end && (start.visible || end.visible) ? [{ start, end }] : []
  })
  const stagger = Math.min(MAX_STAGGER_MS, STAGGER_TOTAL_MS / Math.max(flights.length, 1))
  const animations: Animation[] = []

  flights.forEach(({ start, end }, order) => {
    const delay = order * stagger
    const timing = { duration: FLIGHT_MS, delay, easing: EASING, fill: 'both' as const }

    const ghost = end.element.cloneNode(true) as HTMLElement
    ghost.removeAttribute('data-flight-id')
    ghost.style.cssText = `position:absolute;left:${origin.left + start.x}px;top:${origin.top + start.y}px;margin:0`
    overlay.appendChild(ghost)
    animations.push(
      ghost.animate(
        [
          { transform: 'translate(0px, 0px)', opacity: start.visible ? 1 : 0, offset: 0 },
          { opacity: 1, offset: 0.35 },
          { opacity: 1, offset: 0.65 },
          {
            transform: `translate(${end.x - start.x}px, ${end.y - start.y}px)`,
            opacity: end.visible ? 1 : 0,
            offset: 1,
          },
        ],
        timing
      )
    )
    // 两个视图里小环的深浅不一样，路上跟着变过去。
    const icon = ghost.querySelector('svg')
    if (icon) {
      animations.push(icon.animate([{ color: start.color }, { color: end.color }], timing))
    }
    // 真正的小环等拷贝落地才露出来。
    if (end.visible) {
      animations.push(
        end.element.animate([{ opacity: 0 }, { opacity: 0 }], { duration: delay + FLIGHT_MS })
      )
    }
  })

  let finished = false
  const cleanup = () => {
    if (finished) {
      return
    }
    finished = true
    for (const animation of animations) {
      animation.cancel()
    }
    overlay.remove()
  }
  // 被中途取消时这里会收到拒绝，那时已经收拾过了。
  Promise.all(animations.map((animation) => animation.finished)).then(cleanup, () => undefined)
  return cleanup
}

/**
 * 用法：把返回的 ref 交给包着几个视图的那一层（要是 relative）；
 * 两个视图各自的最外层标上 `data-flight-pane="syllabus"` / `"schedule"`，
 * 不显示时用 FLIGHT_PANE_HIDDEN_CLASS_NAME；
 * 日历里每个小环标上 `data-flight-id={课的编号}`（课表里的不用标）。
 */
export function useLessonFlight({
  enabled,
  lessonIds,
  view,
}: {
  /** 关掉就是直接换视图，不飞。 */
  enabled: boolean
  /** 所有的课，按课表顺序：小环按这个先后出发。 */
  lessonIds: readonly string[]
  /** 现在显示的是哪个视图；不是课表也不是日程时（比如知识地图）不飞。 */
  view: string
}) {
  const containerRef = useRef<HTMLDivElement>(null)
  const previousViewRef = useRef(view)
  const stopRef = useRef<(() => void) | null>(null)

  useLayoutEffect(() => {
    const container = containerRef.current
    const previous = previousViewRef.current
    previousViewRef.current = view
    if (previous === view) {
      return
    }
    // 上一段还没飞完的话先停下。
    stopRef.current?.()
    stopRef.current = null
    if (
      container &&
      enabled &&
      isFlightPane(previous) &&
      isFlightPane(view) &&
      !prefersReducedMotion()
    ) {
      stopRef.current = fly(
        container,
        measurePane(container, previous),
        measurePane(container, view),
        lessonIds
      )
    }
  }, [view, enabled, lessonIds])

  useEffect(() => () => stopRef.current?.(), [])

  return containerRef
}
