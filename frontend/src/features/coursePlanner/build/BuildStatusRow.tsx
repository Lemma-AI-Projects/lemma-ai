/**
 * AI 的步骤进行中时消息流里的一行字，和对话页等首字时的「Thinking...」同样的字号、
 * 颜色和呼吸效果。后端不给中间结果，也不给思考内容，所以只有这一句话。
 */
export function BuildStatusRow({ text }: { text: string }) {
  return (
    <p
      role="status"
      className="flex h-6 w-fit items-center text-[13px] font-medium text-zinc-500"
    >
      <span className="animate-pulse">{text}</span>
    </p>
  )
}
