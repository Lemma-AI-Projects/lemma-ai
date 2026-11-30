import { format } from 'date-fns'

// 年月标题的几种字体样式：
// - weight：月份粗、年份细，同一种颜色。主次靠粗细分，不靠把年份刷成灰色；
// - plain：整行同一种粗细、同一种颜色，粗细和颜色跟产品里其它页面的大标题（课程中心、知识库）一样；
// - serif：整行用衬线体。
export type CalendarHeadingLook = 'weight' | 'plain' | 'serif'

// 衬线体的字体栈。产品里没有带衬线字体的文件，用的是系统自带的：
// macOS 上是 Iowan Old Style，别的系统上是 Georgia 之类，中文是宋体。
const SERIF_FONT_FAMILY =
  '"Iowan Old Style", Charter, Palatino, Georgia, "Songti SC", "Noto Serif CJK SC", serif'

// 月历左上角的年月标题。整行只有一种颜色，没有浅灰的副标题。
export function CalendarMonthHeading({
  look = 'weight',
  month,
}: {
  look?: CalendarHeadingLook
  month: Date
}) {
  const monthName = format(month, 'MMMM')
  const year = format(month, 'yyyy')

  if (look === 'serif') {
    return (
      <h2
        className="shrink-0 text-[27px] leading-none font-normal tracking-[-0.01em] whitespace-nowrap text-zinc-950 lining-nums"
        style={{ fontFamily: SERIF_FONT_FAMILY }}
      >
        {monthName} {year}
      </h2>
    )
  }

  if (look === 'plain') {
    return (
      <h2 className="shrink-0 text-[24px] leading-none font-medium tracking-[-0.015em] whitespace-nowrap text-zinc-950 tabular-nums">
        {monthName} {year}
      </h2>
    )
  }

  return (
    <h2 className="shrink-0 text-[24px] leading-none tracking-[-0.02em] whitespace-nowrap text-zinc-950">
      <span className="font-semibold">{monthName}</span>{' '}
      <span className="font-light tabular-nums">{year}</span>
    </h2>
  )
}
