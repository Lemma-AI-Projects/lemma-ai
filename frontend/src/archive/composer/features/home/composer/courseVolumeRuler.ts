import { type CSSProperties } from 'react'

import {
  COURSE_VOLUME_OPTIONS,
  type CourseVolume,
} from '@/archive/composer/features/home/composer/courseVolume'
import { COURSE_VOLUME_GUIDE } from '@/archive/composer/features/home/composer/courseVolumeGuide'

// 体量尺子的量法，几种尺子样式的体量菜单共用：三档排成一把尺子，哪一档装得多，哪一段就长。

// 尺子从最小的那一档的下限量起。
export const RULER_START = COURSE_VOLUME_GUIDE[COURSE_VOLUME_OPTIONS[0].value].points.min

// 每一档在尺子上占的那一段：从上一档的上限（start）量到自己的上限（end）。
// 5–10、11–20、21–40 量出来是 5、10、20，一档比一档宽一倍。
export const RULER_SPANS = COURSE_VOLUME_OPTIONS.map((option, index) => {
  const end = COURSE_VOLUME_GUIDE[option.value].points.max
  const start =
    index === 0
      ? RULER_START
      : COURSE_VOLUME_GUIDE[COURSE_VOLUME_OPTIONS[index - 1].value].points.max
  return { volume: option.value, start, end, length: end - start }
})

// 三档和下面的刻度用同一种排法，刻度才正好落在两档交界的地方。
export const RULER_ROW_CLASS_NAME = 'flex gap-0.5 px-[3px]'

// 尺子本身：浅灰轨道上一块白片，和右上角的模式切换是同一种做法。
export const RULER_TRACK_CLASS_NAME =
  RULER_ROW_CLASS_NAME + ' h-8 rounded-full bg-zinc-200/60 py-[3px]'

// 尺子上的每一档。
export const RULER_CHIP_CLASS_NAME = 'rounded-full leading-none'

// 一档在尺子上占多宽：按它那一段的长度分。
export function rulerSpanStyle(volume: CourseVolume): CSSProperties {
  const span = RULER_SPANS.find((item) => item.volume === volume)
  return { flex: `${span?.length ?? 1} 1 0%` }
}
