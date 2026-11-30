import { lazy, Suspense } from 'react'
import { type RouteObject, useRoutes } from 'react-router-dom'
import { RequireAuth } from '@/features/auth/RequireAuth'
import { AppLayout } from '@/layouts/AppLayout'
import { BoardSandboxPage } from '@/pages/BoardSandboxPage'
import { ConversationPage } from '@/pages/ConversationPage'
import { CourseBuildPage } from '@/pages/CourseBuildPage'
import { CourseCenterPage } from '@/pages/CourseCenterPage'
import { CourseDashboardPage } from '@/pages/CourseDashboardPage'
import { CourseQuizSandboxPage } from '@/pages/CourseQuizSandboxPage'
import { HomePage } from '@/pages/HomePage'
import { KnowledgeBasePage } from '@/pages/KnowledgeBasePage'
import { LandingPage } from '@/pages/LandingPage'
import { LoginPage } from '@/pages/LoginPage'
import { PluginsPage } from '@/pages/PluginsPage'
import { ProjectPage } from '@/pages/ProjectPage'
import { SchedulePage } from '@/pages/SchedulePage'

// 设计档案（src/archive）：组件定稿那天的调试页，连同当时所有的候选方案。
// 只在开发环境注册、按需加载，所以不进正式的构建产物；侧边栏里没有入口，直接打开 /archive。
const ArchiveRouter = import.meta.env.DEV
  ? lazy(() => import('@/archive/ArchiveRouter'))
  : null

const routes: RouteObject[] = [
  {
    // 公开落地页：独立于登录鉴权和产品 AppLayout。
    path: '/',
    element: <LandingPage />,
  },
  {
    path: '/login',
    element: <LoginPage />,
  },
  {
    element: <RequireAuth />,
    children: [
      {
        path: 'sandbox/board',
        element: <BoardSandboxPage />,
      },
      {
        element: <AppLayout />,
        children: [
          {
            path: 'home',
            element: <HomePage />,
          },
          {
            path: 'schedule',
            element: <SchedulePage />,
          },
          {
            path: 'knowledge',
            element: <KnowledgeBasePage />,
          },
          {
            path: 'plugins',
            element: <PluginsPage />,
          },
          {
            // 可选 id：/chat 为新会话态，采纳预生成 id 后 replace 为
            // /chat/{id}，同一路由避免 remount 杀死进行中的流
            path: 'chat/:id?',
            element: <ConversationPage />,
          },
          {
            // 建课页：首页课程模式发送后先到 /courses/new，后端建好课后换成
            // /courses/{id}/build。两条共用一个页面组件。
            path: 'courses/new',
            element: <CourseBuildPage />,
          },
          {
            path: 'courses/:courseId/build',
            element: <CourseBuildPage />,
          },
          {
            // [sandbox] 临时调试路由，开发完成后可连同沙盒页面整体移除。
            path: 'sandbox/quiz',
            element: <CourseQuizSandboxPage />,
          },
          {
            // 课程中心 -> 课程仪表盘的样式预览，mock 驱动，尚无后端契约。
            path: 'sandbox/courses',
            element: <CourseCenterPage />,
          },
          {
            path: 'sandbox/courses/:courseId',
            element: <CourseDashboardPage />,
          },
          {
            path: 'project/:id',
            element: <ProjectPage />,
          },
          ...(ArchiveRouter
            ? [
                {
                  path: 'archive/*',
                  element: (
                    <Suspense fallback={null}>
                      <ArchiveRouter />
                    </Suspense>
                  ),
                },
              ]
            : []),
        ],
      },
    ],
  },
]

export function AppRouter() {
  return useRoutes(routes)
}
