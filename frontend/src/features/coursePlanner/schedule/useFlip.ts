import { useCallback, useLayoutEffect, useRef } from 'react'

// 内容重新排过之后，让挪了位置的东西从旧位置滑到新位置，而不是一下子跳过去。
// 给「改了排期计划，课换到别的日子」用：输入变了，结果跟着变，滑动说的是「这节课从哪天挪到了哪天」。
//
// 用法：把 `containerRef` 交给包着这些东西的那一层，每个要跟踪的元素标上 `data-flip-id`（在容器里不重复）；
// `layoutKey` 变了就算重新排过一次；再把 `remeasure` 接到容器的 `onTransitionEnd` 上：
// 收展的过渡结束之后，位置要重新记一次。
//
// - 之前就在的：从旧位置滑过来；之前不在（或者之前看不见）的：淡入。
// - 标了号的元素可以套着标了号的元素（一周套着这周的课）：里面的只滑它相对外面那一层多挪的那一段。
// - 系统设置了「减少动态效果」时直接换。

const SLIDE_MS = 360
const FADE_MS = 240
const EASING = 'cubic-bezier(0.22, 1, 0.36, 1)'

interface Spot {
  x: number
  y: number
}

function prefersReducedMotion(): boolean {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** 容器里看得见的、标了号的元素，和它们现在的位置（相对容器）。收起的部分里的不算。 */
function measure(container: HTMLElement): Map<string, { element: HTMLElement; spot: Spot }> {
  const origin = container.getBoundingClientRect()
  const found = new Map<string, { element: HTMLElement; spot: Spot }>()
  for (const element of container.querySelectorAll<HTMLElement>('[data-flip-id]')) {
    if (element.closest('[inert]')) {
      continue
    }
    const rect = element.getBoundingClientRect()
    found.set(element.dataset.flipId ?? '', {
      element,
      spot: { x: rect.left - origin.left, y: rect.top - origin.top },
    })
  }
  return found
}

function toSpots(
  found: ReadonlyMap<string, { element: HTMLElement; spot: Spot }>
): Map<string, Spot> {
  const spots = new Map<string, Spot>()
  for (const [id, { spot }] of found) {
    spots.set(id, spot)
  }
  return spots
}

export function useFlip<T extends HTMLElement>(layoutKey: string) {
  const containerRef = useRef<T>(null)
  const spotsRef = useRef<ReadonlyMap<string, Spot>>(new Map())
  const layoutKeyRef = useRef(layoutKey)
  const animationsRef = useRef<Animation[]>([])

  /** 记下现在的位置。正在滑的时候不记：那时量到的是滑到一半的位置。 */
  const remeasure = useCallback(() => {
    const container = containerRef.current
    if (!container || animationsRef.current.some((item) => item.playState === 'running')) {
      return
    }
    spotsRef.current = toSpots(measure(container))
  }, [])

  useLayoutEffect(() => {
    const container = containerRef.current
    if (!container) {
      return
    }
    if (layoutKeyRef.current === layoutKey) {
      remeasure()
      return
    }
    layoutKeyRef.current = layoutKey

    // 上一次还没滑完的先停下，再量：量到的才是排好之后的位置。
    for (const animation of animationsRef.current) {
      animation.cancel()
    }
    animationsRef.current = []
    const current = measure(container)
    const previous = spotsRef.current
    spotsRef.current = toSpots(current)
    if (prefersReducedMotion()) {
      return
    }

    // 每个元素从旧位置到新位置差多少；之前不在的没有。
    const shifts = new Map<HTMLElement, Spot>()
    for (const [id, { element, spot }] of current) {
      const before = previous.get(id)
      if (before) {
        shifts.set(element, { x: before.x - spot.x, y: before.y - spot.y })
      }
    }
    for (const { element } of current.values()) {
      const outer = element.parentElement?.closest<HTMLElement>('[data-flip-id]') ?? null
      const shift = shifts.get(element)
      if (!shift) {
        // 新出现的淡入；外面那一层也是新出现的话，跟着它一起淡入就够了。
        if (!outer || shifts.has(outer)) {
          animationsRef.current.push(
            element.animate([{ opacity: 0 }, { opacity: 1 }], {
              duration: FADE_MS,
              easing: 'ease-out',
            })
          )
        }
        continue
      }
      // 外面那一层自己也在滑，里面的只补上多出来的那一段。
      const outerShift = (outer && shifts.get(outer)) || { x: 0, y: 0 }
      const x = shift.x - outerShift.x
      const y = shift.y - outerShift.y
      if (Math.abs(x) < 0.5 && Math.abs(y) < 0.5) {
        continue
      }
      animationsRef.current.push(
        element.animate(
          [{ transform: `translate(${x}px, ${y}px)` }, { transform: 'translate(0px, 0px)' }],
          { duration: SLIDE_MS, easing: EASING }
        )
      )
    }
  })

  return { containerRef, remeasure }
}
