// 输入框上方那块内容（比如问卷）升起和收起的动画参数。
//
// 收起时，留在消息流里的那一行（比如「继续回答」）要用同样的时长和曲线长出来：
// 上面那块在变矮、消息流里这一行在变高，两边同步，消息列表才是平着滑下来，中间不会跳。
export const DOCK_ENTER_DURATION = 320
export const DOCK_EXIT_DURATION = 260
export const DOCK_EASING = 'cubic-bezier(0.22, 1, 0.36, 1)'

export function prefersReducedMotion() {
  return window.matchMedia('(prefers-reduced-motion: reduce)').matches
}
