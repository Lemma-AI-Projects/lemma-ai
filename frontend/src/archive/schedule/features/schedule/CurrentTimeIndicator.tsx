// [档案] 更早的周视图留下的文件：存档时已经没有任何页面在用，日程档案页里也看不到它。原样保存，只多了这一行说明。
interface CurrentTimeIndicatorProps {
  top: number
}

export function CurrentTimeIndicator({ top }: CurrentTimeIndicatorProps) {
  return (
    <div
      className="pointer-events-none absolute -left-3 right-0 z-10"
      style={{ top }}
    >
      <div className="h-px bg-red-500" />
    </div>
  )
}
