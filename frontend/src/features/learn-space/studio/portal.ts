/**
 * Studio 内需要 `createPortal` 到 body 的浮层（引文预览、后续 CodeMirror 提示等）
 * 必须挂回 `.learn-space-studio` 根容器内，才能继续继承作用域化的 CSS 变量
 * 与 `.dark` 主题类，而不是漂在未作用域化的 body 上。
 */
export function getStudioPortalContainer(): Element | null {
  if (typeof document === 'undefined') {
    return null
  }
  return document.querySelector('.learn-space-studio') ?? document.body
}
