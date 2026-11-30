import {
  useState,
  type ComponentProps,
  type CSSProperties,
  type KeyboardEvent,
  type ReactNode,
  type Ref,
} from 'react'
import { CornerDownLeft, PenLine } from 'lucide-react'

import { cn } from '@/lib/utils'

// 问卷里「没有合适的选项，自己写一句」的几种输入处（候选，供 Sandbox 对比）。
// 它们只负责把字收进来：写的字由外面持有（`text`），按回车或点右边的小按钮是「填入」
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
// `quiet`：旁边紧挨着「下一题」「提交」这样的主按钮时用浅灰的，不和它抢。
function CommitButton({ onCommit, quiet = false }: { onCommit: () => void; quiet?: boolean }) {
  return (
    <button
      type="button"
      aria-label="填入"
      title="填入"
      // 点它的时候不把焦点从输入框里拿走：多选题填完一条可以接着写下一条。
      onMouseDown={(event) => event.preventDefault()}
      onClick={onCommit}
      className={cn(
        'inline-flex size-[22px] shrink-0 animate-in items-center justify-center rounded-full outline-none transition-colors duration-150 fade-in-0 zoom-in-75 focus-visible:ring-2 focus-visible:ring-zinc-300 focus-visible:ring-offset-1',
        quiet
          ? 'bg-zinc-100 text-zinc-600 hover:bg-zinc-200 hover:text-zinc-950'
          : 'bg-zinc-900 text-white hover:bg-zinc-700'
      )}
    >
      <CornerDownLeft className="size-3" strokeWidth={2.5} />
    </button>
  )
}

// 选项列表最后的「其他」那一行：长得和别的选项一样（行首是同一种标记，由外面传进来），
// 只是文字的位置是一个输入框。没点进去时写着「其他」，点进去之后提示换成「写下你的回答」。
export function QuestionnaireCustomRow({
  className,
  mark,
  onCommit,
  onTextChange,
  text,
  textareaRef,
}: {
  className?: string
  mark: ReactNode
  onCommit: () => void
  onTextChange: (text: string) => void
  text: string
  textareaRef?: Ref<HTMLTextAreaElement>
}) {
  const [focused, setFocused] = useState(false)

  return (
    // 整行都是这个输入框的点击范围；悬停、点进去之后和别的选项悬停时垫同一层底色。
    <label
      className={cn(
        'group flex w-full cursor-text items-start gap-2.5 rounded-lg px-2.5 py-[7px] text-[14.5px] leading-[22px] transition-colors focus-within:bg-black/[0.045] hover:bg-black/[0.045]',
        className
      )}
    >
      {mark}
      <CustomTextarea
        ref={textareaRef}
        aria-label="其他回答"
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

// 面板最下面的回答栏：一条白底细边的输入框（和聊天输入框同一种材质，矮得多），
// 左边一支笔，说明这里是写字的地方。
export function QuestionnaireCustomBar({
  besidePrimary,
  onCommit,
  onTextChange,
  text,
  textareaRef,
}: {
  // 右边是不是紧挨着「下一题」「提交」。是的话，栏里的「填入」按钮用浅灰的。
  besidePrimary: boolean
  onCommit: () => void
  onTextChange: (text: string) => void
  text: string
  textareaRef?: Ref<HTMLTextAreaElement>
}) {
  return (
    // 36px 高：22px 的一行字，上下各 6px，加上下两条 1px 的边。圆角是高度的一半。
    // 左边距和间距是凑出来的：笔和上面选项行首的圆在同一条竖线上，字和选项的字左边对齐。
    <label className="flex min-h-9 min-w-0 flex-1 cursor-text items-start gap-3 rounded-[18px] border border-zinc-200 bg-white py-[6px] pr-[6px] pl-[11px] text-[14.5px] leading-[22px] transition-colors focus-within:border-zinc-300">
      <PenLine aria-hidden className="mt-[3px] size-4 shrink-0 text-zinc-400" />
      <CustomTextarea
        ref={textareaRef}
        aria-label="其他回答"
        placeholder="写下其他回答"
        text={text}
        onTextChange={onTextChange}
        onCommit={onCommit}
        className="placeholder:text-zinc-400"
      />
      {text.trim() !== '' && <CommitButton quiet={besidePrimary} onCommit={onCommit} />}
    </label>
  )
}

// 聊天输入框左下角的一枚标签：问卷展开时放在加号的位置上，说明这个输入框现在是用来写回答的。
// 大小和加号按钮一样高，同一种细边。
export function QuestionnaireComposerTag() {
  return (
    <span className="inline-flex h-[33px] items-center gap-1.5 rounded-full border border-zinc-200 px-3 text-[13.5px] text-zinc-600">
      <PenLine aria-hidden className="size-3.5" />
      其他回答
    </span>
  )
}
