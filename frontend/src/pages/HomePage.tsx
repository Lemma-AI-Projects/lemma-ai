import { useMemo, useState } from 'react'
import { isSameDay, startOfDay } from 'date-fns'
import { useNavigate } from 'react-router-dom'

import { ActionChip } from '@/components/ActionChip'
import type { CourseBuildStartInput } from '@/features/coursePlanner'
import {
  HomeComposer,
  type HomeComposerMessage,
} from '@/features/home/composer/HomeComposer'
import { HomeUserMenu } from '@/features/home/HomeUserMenu'
import { getScheduleTasks } from '@/features/schedule/getScheduleTasks'
import { composerAttachmentLibrary, composerSpaces } from '@/mock/homeComposer'
import { suggestions } from '@/mock/homeSuggestions'

export function HomePage() {
  const navigate = useNavigate()
  const [today] = useState(() => startOfDay(new Date()))

  // 输入框左上角「今日」入口里的任务：和日程页读的是同一份日程数据，两边对得上。
  const todayTasks = useMemo(
    () =>
      getScheduleTasks(today)
        .filter((task) => isSameDay(task.date, today))
        .map((task) => ({
          id: task.id,
          title: task.title,
          progress: Math.round(task.progressRatio * 100),
        })),
    [today]
  )

  // 课程模式：进入建课页，由它把这句话和课程设置交给后端开始建课；
  // requestId 让刷新、重试时重发的还是同一门课。
  // 聊天模式：进入新会话态的 chat 页并自动发出这条消息，
  // 对话创建（采纳预生成 id）由 chat 页的流式链路完成。
  const handleSend = ({ mode, text, volume, schedule }: HomeComposerMessage) => {
    if (mode === 'course') {
      const start: CourseBuildStartInput = {
        text,
        volume,
        schedule,
        requestId: crypto.randomUUID(),
      }
      navigate('/courses/new', { state: start })
      return
    }
    navigate('/chat', {
      state: {
        initialMessage: text,
        messageKey: crypto.randomUUID(),
      },
    })
  }

  return (
    <div className="relative h-full overflow-y-auto rounded-md border border-zinc-200/80 bg-zinc-50">
      {/* 今天的进度在输入框左上角的「今日」入口里，这里只放账号菜单。 */}
      <div className="absolute right-4 top-4 flex items-center gap-2">
        <HomeUserMenu />
      </div>
      <div className="flex h-full flex-col items-center justify-center px-6">
        <div className="w-full max-w-2xl space-y-6">
          <div className="space-y-2 text-center">
            <h1 className="text-2xl font-semibold tracking-tight text-zinc-900">
              What do you want to learn?
            </h1>
            <p className="text-sm text-zinc-500">
              Describe a topic, paste a link, or ask a question to get started.
            </p>
          </div>
          <HomeComposer
            todayTasks={todayTasks}
            spaces={composerSpaces}
            attachmentLibrary={composerAttachmentLibrary}
            onSend={handleSend}
          />
          <div className="flex flex-wrap justify-center gap-2">
            {suggestions.map((s) => (
              <ActionChip
                key={s.label}
                icon={s.icon}
                iconColor={s.iconColor}
                label={s.label}
              />
            ))}
          </div>
        </div>
      </div>
    </div>
  )
}
