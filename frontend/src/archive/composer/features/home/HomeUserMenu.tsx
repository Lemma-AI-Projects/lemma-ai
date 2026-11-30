// [档案] 替身：只画出首页右上角账号头像的样子，点了没有菜单。
// 原件连着登录状态、账号接口和设置弹窗，档案里不带这些。
import { UserAvatar } from '@/components/UserAvatar'

export function HomeUserMenu() {
  return (
    <UserAvatar
      name="用户"
      color="#71717a"
      showBadge
      aria-label="Open account menu"
      className="ms-0.5 rounded-full outline-none"
    />
  )
}
