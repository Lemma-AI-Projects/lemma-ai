export type LearnSpaceMode = 'grid' | 'canvas' | 'wandering'

export interface ModeTab {
  key: LearnSpaceMode
  label: string
  en: string
  role: string
}

export const MODE_TABS: ModeTab[] = [
  { key: 'grid', label: '网格', en: 'Grid', role: '看现在' },
  { key: 'canvas', label: '画布', en: 'Canvas', role: '看怎么走到现在' },
  { key: 'wandering', label: '漫游', en: 'Wandering', role: '继续前进' },
]

/**
 * 评审页的 URL 参数只接受三个已知值。
 * 未知值不报错、不空屏 —— 回落到网格，让链接永远能打开。
 */
export function parseMode(raw: string | null): LearnSpaceMode {
  return raw === 'canvas' || raw === 'wandering' ? raw : 'grid'
}
