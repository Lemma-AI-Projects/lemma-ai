import {
  useLayoutEffect,
  useRef,
  useState,
  type ComponentProps,
  type ReactNode,
  type Ref,
} from 'react'
import { Share2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import {
  DOCK_EASING,
  DOCK_ENTER_DURATION,
  DOCK_EXIT_DURATION,
  prefersReducedMotion,
} from './conversationDockMotion'
import { ConversationInput } from './ConversationInput'

export function ConversationLayout({
  children,
  input,
  inputDock,
  moreMenu,
  scrollRef,
}: {
  children: ReactNode
  input: Omit<ComponentProps<typeof ConversationInput>, 'className'>
  // 贴在输入框上方的一块内容（比如问卷）。有内容时，一块浅灰托盘把它和输入框包在一起。
  // 传进来时从输入框上沿升起；改成不传（null）时先收回去再消失，调用方不用管动画。
  inputDock?: ReactNode
  moreMenu: ReactNode
  scrollRef?: Ref<HTMLDivElement>
}) {
  const dockRef = useRef<HTMLDivElement>(null)
  const trayRef = useRef<HTMLDivElement>(null)
  // 输入框上方那块内容现在有多高。它盖在消息列表上面，所以消息列表底部要多留出这么多，
  // 不然最后几条消息滚不到它上面来。没有内容时是 0。
  const [dockHeight, setDockHeight] = useState(0)
  const hasDock = inputDock != null && inputDock !== false
  // 最近一次传进来的内容。inputDock 变空之后，还要靠它把收起的动画播完，播完再丢掉。
  const [retainedDock, setRetainedDock] = useState<ReactNode>(null)
  if (hasDock && retainedDock !== inputDock) {
    setRetainedDock(inputDock)
  }
  const shownDock = hasDock ? inputDock : retainedDock
  const showsDock = shownDock != null && shownDock !== false
  // 一段动画被下一段打断时停在哪：下一段从这里接着走，不从头跳。
  const interruptedRef = useRef<{ height: number; opacity: number } | null>(null)

  useLayoutEffect(() => {
    const dock = dockRef.current
    if (!dock) return undefined
    const observer = new ResizeObserver(() => setDockHeight(dock.offsetHeight))
    observer.observe(dock)
    return () => observer.disconnect()
  }, [])

  // 内容出现时从输入框上沿升起来，撤掉时收回去。
  useLayoutEffect(() => {
    const dock = dockRef.current
    const from = interruptedRef.current
    interruptedRef.current = null
    // 上一段动画已经取消，这里量到的是内容本来的高度；0 说明这块本来就是空的。
    const height = dock?.offsetHeight ?? 0
    if (!dock || height === 0) return undefined
    const reduceMotion = prefersReducedMotion()
    const animations: Animation[] = []

    if (hasDock) {
      if (reduceMotion) return undefined
      animations.push(
        dock.animate(
          [
            { height: `${from?.height ?? 0}px`, opacity: from?.opacity ?? 0 },
            { height: `${height}px`, opacity: 1 },
          ],
          { duration: DOCK_ENTER_DURATION, easing: DOCK_EASING }
        )
      )
    } else {
      // 收起：内容一边变矮一边淡出，托盘跟着淡出；播完才真的撤掉内容。
      // 停在最后一帧（fill: forwards），撤掉之前不会闪回原样。
      const options: KeyframeAnimationOptions = {
        duration: reduceMotion ? 0 : DOCK_EXIT_DURATION,
        easing: DOCK_EASING,
        fill: 'forwards',
      }
      const opacity = from?.opacity ?? 1
      const exit = dock.animate(
        [
          { height: `${from?.height ?? height}px`, opacity },
          { height: '0px', opacity: 0 },
        ],
        options
      )
      exit.onfinish = () => setRetainedDock(null)
      animations.push(exit)
      const tray = trayRef.current
      if (tray) {
        animations.push(tray.animate([{ opacity }, { opacity: 0 }], options))
      }
    }

    return () => {
      if (animations[0].playState === 'running') {
        interruptedRef.current = {
          height: dock.getBoundingClientRect().height,
          opacity: Number(getComputedStyle(dock).opacity),
        }
      }
      animations.forEach((animation) => animation.cancel())
    }
  }, [hasDock])

  return (
    <div className="relative flex h-full flex-col rounded-md border border-zinc-200/80 bg-zinc-50 [--conversation-width:44rem]">
      <div className="absolute right-3.75 top-3.75 z-10 flex items-center gap-2.75">
        <Button
          variant="outline"
          aria-label="Share conversation"
          className="size-[34px] rounded-full bg-transparent p-0 hover:bg-muted"
        >
          <Share2 className="size-4" />
        </Button>
        {moreMenu}
      </div>

      <div className="relative flex min-h-0 flex-1 flex-col pt-16">
        <div ref={scrollRef} className="scrollbar-fade min-h-0 flex-1 overflow-y-auto px-6">
          <div
            className="mx-auto flex min-h-full w-full max-w-(--conversation-width) flex-col pb-40"
            style={
              dockHeight > 0
                ? { paddingBottom: `calc(10rem + ${dockHeight}px)` }
                : undefined
            }
          >
            {children}
          </div>
        </div>

        {/* Reserve the same gutters as the message scroller on classic scrollbars. */}
        <div className="scrollbar-fade pointer-events-none absolute inset-x-0 bottom-0 z-10 flex flex-col overflow-hidden px-6">
          <div className="pointer-events-auto relative z-10">
            <div className="relative mx-auto w-full max-w-(--conversation-width)">
              {/* 托盘比输入框左右和下方各宽出 6px，而不是把输入框往里挤：
                  上方的内容出现或消失时，输入框本身一动不动。
                  圆角 = 输入框圆角（24px）+ 这 6px。 */}
              {showsDock && (
                <div
                  ref={trayRef}
                  aria-hidden
                  className="absolute -inset-x-1.5 top-0 -bottom-1.5 animate-in rounded-[30px] bg-zinc-100 duration-200 fade-in-0"
                />
              )}
              {/* 正在收起的内容只是在播动画，不能再点、不能再聚焦。 */}
              <div ref={dockRef} inert={!hasDock} className="relative overflow-hidden">
                {shownDock}
              </div>
              <ConversationInput {...input} className="relative w-full" />
            </div>
          </div>
          {/* The mask fills the transparent corners at the bottom of the input. */}
          <div aria-hidden className="relative z-0 -mt-6">
            <div className="mx-auto h-12 w-full max-w-(--conversation-width) bg-zinc-50" />
          </div>
        </div>
      </div>
    </div>
  )
}
