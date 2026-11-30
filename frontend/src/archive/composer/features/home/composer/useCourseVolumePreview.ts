import { useState } from 'react'

import { type CourseVolume } from '@/archive/composer/features/home/composer/courseVolume'

// 体量菜单里的「先看看」：鼠标或键盘停在哪一档上，图和说明就先换成那一档的；
// 移开了回到选定的那一档。只是看，不改选定的值。
export function useCourseVolumePreview(value: CourseVolume) {
  const [previewed, setPreviewed] = useState<CourseVolume | null>(null)

  return {
    // 现在图和说明讲的是哪一档。
    shown: previewed ?? value,
    preview: (volume: CourseVolume) => setPreviewed(volume),
    endPreview: () => setPreviewed(null),
  }
}
