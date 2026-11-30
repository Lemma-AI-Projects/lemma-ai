import {
  useState,
  type ComponentProps,
  type CSSProperties,
  type KeyboardEvent,
  type ReactNode,
  type Ref,
} from 'react'
import { CornerDownLeft } from 'lucide-react'

import { cn } from '@/lib/utils'

// 问卷里「没有合适的选项，自己写一句」的那一行。
// 它只负责把字收进来：写的字由外面持有（`text`），按回车或点右边的小按钮是「填入」
// （`onCommit`），记成哪道题的回答、记完之后怎么办由问卷面板决定。

// 写回答的那个输入框：一行起步，写多了自己长高。回车填入，Shift+回车换行，Esc 放下。
function CustomTextarea({
  className,
  onCommit,
  onTextChange,
  text,
  ...props
}: Omit<ComponentProps<'textarea'>, 'onChange' | 'onKeyDown' | 'rows' | 'value'> & {
  onCommit: () => void
  onTextChange: (text: string) => void
  text: string
}) {
  const handleKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    // 输入法还在选字时的回车是确认候选，不算填入。
    if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault()
      onCommit()
      return
    }
    if (event.key === 'Escape') {
      event.currentTarget.blur()
    }
  }

  return (
    <textarea
      {...props}
      rows={1}
      value={text}
      onChange={(event) => onTextChange(event.target.value)}
      onKeyDown={handleKeyDown}
      className={cn(
        'scrollbar-hidden max-h-[110px] min-w-0 flex-1 resize-none overflow-y-auto border-0 bg-transparent p-0 text-zinc-900 outline-none [overflow-wrap:anywhere]',
        className
      )}
      style={{ fieldSizing: 'content' } as CSSProperties}
    />
  )
}

// 写了字之后才出现的「填入」按钮，和按回车是一回事。
function CommitButton({ onCommit }: { onCommit: () => void }) {
  return (
    <button
      type="button"
      aria-label="填入"
      title="填入"
      // 点它的时候不把焦点从输入框里拿走：多选题填完一条可以接着写下一条。
      onMouseDown={(event) => event.preventDefault()}
      onClick={onCommit}
      className="inline-flex size-[22px] shrink-0 animate-in items-center justify-center rounded-full bg-zinc-900 text-white outline-none transition-colors duration-150 fade-in-0 zoom-in-75 hover:bg-zinc-700 focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-1"
    >
      <CornerDownLeft className="size-3" strokeWidth={2.5} />
    </button>
  )
}

// 选项列表最后的「其他」那一行：长得和别的选项一样（行首是同一种标记，由外面传进来），
// 只是文字的位置是一个输入框。没点进去时写着「其他」，点进去之后提示换成「写下你的回答」。
export function QuestionnaireCustomRow({
  mark,
  maxLength,
  onCommit,
  onTextChange,
  text,
  textareaRef,
}: {
  mark: ReactNode
  maxLength?: number
  onCommit: () => void
  onTextChange: (text: string) => void
  text: string
  textareaRef?: Ref<HTMLTextAreaElement>
}) {
  const [focused, setFocused] = useState(false)

  return (
    // 整行都是这个输入框的点击范围；悬停、点进去之后和别的选项悬停时垫同一层底色。
    <label className="group flex w-full cursor-text items-start gap-2.5 rounded-lg px-2.5 py-[7px] text-[14.5px] leading-[22px] transition-colors focus-within:bg-black/[0.045] hover:bg-black/[0.045]">
      {mark}
      <CustomTextarea
        ref={textareaRef}
        aria-label="其他回答"
        maxLength={maxLength}
        placeholder={focused ? '写下你的回答' : '其他'}
        text={text}
        onTextChange={onTextChange}
        onCommit={onCommit}
        onFocus={() => setFocused(true)}
        onBlur={() => setFocused(false)}
        // 没点进去时「其他」要像一个选项的名字，比普通的提示文字深一档。
        className={focused ? 'placeholder:text-zinc-400' : 'placeholder:text-zinc-500'}
      />
      {text.trim() !== '' && <CommitButton onCommit={onCommit} />}
    </label>
  )
}
