import { lazy, type ComponentType, type LazyExoticComponent } from 'react'

// 档案里存了哪些组件。每个组件定稿时，把它当时的整个调试页（页面、全部候选方案、示例数据）
// 原样存进 archive/<id>/，在这里登记一项。选中的和没选中的方案都在那一页里，原来的切换开关也在。
export interface ArchiveEntry {
  // 网址：/archive/<id>。一般就是目录名；一个目录里存了两页时（输入框），每一页各登记一项。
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
  // 输入框的两页存在同一个目录（archive/composer/）里，用的是同一份代码：
  // 一页把所有候选样式排开，一页是选定的样式放进首页之后的样子。
  {
    id: 'composer',
    title: '输入框',
    archivedOn: '2026-11-30',
    formerRoute: '/sandbox/composer',
    Page: lazy(() =>
      import('./composer/pages/ComposerSandboxPage').then((module) => ({
        default: module.ComposerSandboxPage,
      }))
    ),
  },
  {
    id: 'composer-home',
    title: '输入框（首页预览）',
    archivedOn: '2026-11-30',
    formerRoute: '/sandbox/home',
    Page: lazy(() =>
      import('./composer/pages/HomeSandboxPage').then((module) => ({
        default: module.HomeSandboxPage,
      }))
    ),
  },
  // 这一页里没有被采纳的设计，整页存档。
  {
    id: 'chat',
    title: 'Chat Sandbox',
    archivedOn: '2026-11-30',
    formerRoute: '/sandbox/chat',
    Page: lazy(() =>
      import('./chat/pages/ChatSandboxPage').then((module) => ({
        default: module.ChatSandboxPage,
      }))
    ),
  },
  // 四个子页：课程工具卡片、知识地图与课表、日程排期、Streamdown 样式。
  {
    id: 'sandbox',
    title: 'Sandbox',
    archivedOn: '2026-11-30',
    formerRoute: '/sandbox',
    Page: lazy(() =>
      import('./sandbox/pages/ConversationSandboxPage').then((module) => ({
        default: module.ConversationSandboxPage,
      }))
    ),
  },
]
