import { useEffect, useState } from 'react'

import { revealTimeline } from './buildOutline'

const ALL = Number.POSITIVE_INFINITY

function prefersReducedMotion() {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/**
 * 「知识地图与课表」卡片的浮现：后端一步做完才整份给出，页面按设计稿的节奏一点点放出来。
 *
 * 只有这个页面亲眼看着它从没有到有时才放：挂载时那一半还没生成（revealPoints /
 * revealLessons 由挂载时的步骤定下，之后不再变），之后到了才浮现。刷新、过几天回来时
 * 直接显示结果。系统设了「减少动态效果」时不浮现。课表比知识点先放完到了，也先把
 * 知识点放完再放课。
 *
 * 返回已经放出来的数量；不浮现的那一半是 Infinity。
 */
export function useOutlineReveal({
  pointTotal,
  lessonTotal,
  revealPoints,
  revealLessons,
}: {
  pointTotal: number
  lessonTotal: number
  revealPoints: boolean
  revealLessons: boolean
}) {
  const [reduced] = useState(prefersReducedMotion)
  const [revealedPoints, setRevealedPoints] = useState(revealPoints && !reduced ? 0 : ALL)
  const [revealedLessons, setRevealedLessons] = useState(revealLessons && !reduced ? 0 : ALL)
  const { pointStepMs, lessonStepMs } = revealTimeline(pointTotal, lessonTotal)

  useEffect(() => {
    if (pointTotal === 0) {
      return undefined
    }
    if (revealedPoints < pointTotal) {
      const timer = window.setTimeout(() => setRevealedPoints((count) => count + 1), pointStepMs)
      return () => window.clearTimeout(timer)
    }
    // 课多放一拍：最后一节放出来之后，它的图标再转一拍才停。
    if (lessonTotal > 0 && revealedLessons <= lessonTotal) {
      const timer = window.setTimeout(() => setRevealedLessons((count) => count + 1), lessonStepMs)
      return () => window.clearTimeout(timer)
    }
    return undefined
  }, [lessonStepMs, lessonTotal, pointStepMs, pointTotal, revealedLessons, revealedPoints])

  return { revealedPoints, revealedLessons }
}
