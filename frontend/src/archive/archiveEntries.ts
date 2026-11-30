import { lazy, type ComponentType, type LazyExoticComponent } from 'react'

// 档案里存了哪些组件。每个组件定稿时，把它当时的整个调试页（页面、全部候选方案、示例数据）
// 原样存进 archive/<id>/，在这里登记一项。选中的和没选中的方案都在那一页里，原来的切换开关也在。
export interface ArchiveEntry {
  // 目录名，也是网址：/archive/<id>。
  id: string
  title: string
  // 存档的日期（yyyy-MM-dd）。页面看到的就是这一天的样子，之后不再更新。
  archivedOn: string
  // 存档之前这一页在哪里。
  formerRoute: string
  // 按需加载：打开档案首页时不会把每一项的代码都拉下来。
  Page: LazyExoticComponent<ComponentType>
}

export const ARCHIVE_ENTRIES: ArchiveEntry[] = [
  {
    id: 'questionnaire',
    title: '问卷',
    archivedOn: '2026-11-30',
    formerRoute: '/sandbox/questionnaire',
    Page: lazy(() =>
      import('./questionnaire/pages/QuestionnaireSandboxPage').then((module) => ({
        default: module.QuestionnaireSandboxPage,
      }))
    ),
  },
  {
    id: 'schedule',
    title: '日程',
    archivedOn: '2026-11-30',
    formerRoute: '/sandbox/schedule',
    Page: lazy(() =>
      import('./schedule/pages/ScheduleSandboxPage').then((module) => ({
        default: module.ScheduleSandboxPage,
      }))
    ),
  },
]
