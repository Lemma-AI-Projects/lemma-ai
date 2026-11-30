import { Dialog as DialogPrimitive } from 'radix-ui'
import { Button } from '@/components/ui/button'
import { cn } from '@/lib/utils'
import { shortenRequest } from './shortenRequest'

// 有名字的课写课程名；课表写完之前还没有名字，写用户说的那句话。
function describeDeletion(courseTitle: string | null, originalRequest: string | undefined) {
  if (courseTitle) {
    return `将删除《${courseTitle}》的全部内容。此操作不可撤销。`
  }
  return `将删除「${shortenRequest(originalRequest ?? '')}」这门课的全部内容。此操作不可撤销。`
}

export function DeleteCourseDialog({
  open,
  onOpenChange,
  courseTitle,
  originalRequest,
  onConfirm,
  isPending = false,
  isError = false,
}: {
  open: boolean
  onOpenChange: (open: boolean) => void
  courseTitle: string | null
  /** 没有课程名时用。 */
  originalRequest?: string
  onConfirm: () => void
  isPending?: boolean
  isError?: boolean
}) {
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/40 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0" />
        <DialogPrimitive.Content
          className={cn(
            'fixed top-1/2 left-1/2 z-50 w-[calc(100vw-2rem)] max-w-md -translate-x-1/2 -translate-y-1/2 overflow-hidden rounded-2xl bg-background shadow-xl outline-hidden',
            'data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95'
          )}
        >
          <div className="px-5 pt-5">
            <DialogPrimitive.Title className="text-lg font-normal text-foreground">
              删除课程
            </DialogPrimitive.Title>
            <DialogPrimitive.Description className="mt-2 text-sm leading-6 text-muted-foreground">
              {describeDeletion(courseTitle, originalRequest)}
            </DialogPrimitive.Description>
            {isError && (
              <p className="mt-3 text-xs text-destructive">删除失败，请重试</p>
            )}
          </div>

          <div className="flex items-center justify-end gap-2 px-4 pt-5 pb-4">
            <DialogPrimitive.Close asChild>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                className="rounded-full"
              >
                取消
              </Button>
            </DialogPrimitive.Close>
            <Button
              type="button"
              size="sm"
              variant="destructive"
              disabled={isPending}
              onClick={onConfirm}
              className="rounded-full"
            >
              {isPending ? '删除中…' : '删除'}
            </Button>
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  )
}
