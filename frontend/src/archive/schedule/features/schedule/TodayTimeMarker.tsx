// [档案] 更早的周视图留下的文件：存档时已经没有任何页面在用，日程档案页里也看不到它。原样保存，只多了这一行说明。
interface TodayTimeMarkerProps {
  top: number
}

export function TodayTimeMarker({ top }: TodayTimeMarkerProps) {
  return (
    <div
      className="pointer-events-none absolute -left-px -right-px z-10 flex items-center"
      style={{ top, transform: 'translateY(calc(-50% + 0.5px))' }}
    >
      <div className="h-2.5 w-0.5 shrink-0 bg-red-500" />
      <div className="h-[2px] flex-1 bg-red-500" />
    </div>
  )
}
