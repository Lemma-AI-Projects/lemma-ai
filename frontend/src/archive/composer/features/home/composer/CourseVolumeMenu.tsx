import { CourseVolumeDotsMenu } from '@/archive/composer/features/home/composer/CourseVolumeDotsMenu'
import { CourseVolumeExamplesMenu } from '@/archive/composer/features/home/composer/CourseVolumeExamplesMenu'
import { CourseVolumeListMenu } from '@/archive/composer/features/home/composer/CourseVolumeListMenu'
import { CourseVolumeMapMenu } from '@/archive/composer/features/home/composer/CourseVolumeMapMenu'
import { CourseVolumeRangeMenu } from '@/archive/composer/features/home/composer/CourseVolumeRangeMenu'
import { CourseVolumeReadoutRulerMenu } from '@/archive/composer/features/home/composer/CourseVolumeReadoutRulerMenu'
import { CourseVolumeRulerMenu } from '@/archive/composer/features/home/composer/CourseVolumeRulerMenu'
import { CourseVolumeSliderMenu } from '@/archive/composer/features/home/composer/CourseVolumeSliderMenu'
import { CourseVolumeSpecMenu } from '@/archive/composer/features/home/composer/CourseVolumeSpecMenu'
import { CourseVolumeTickRulerMenu } from '@/archive/composer/features/home/composer/CourseVolumeTickRulerMenu'
import { CourseVolumeTilesMenu } from '@/archive/composer/features/home/composer/CourseVolumeTilesMenu'
import { type CourseVolume } from '@/archive/composer/features/home/composer/courseVolume'

// 体量菜单的候选样式。
//
// 第三轮：尺子和 ruler 一样，换掉尺子下面那一行灰色小字。
// - ruler-ticks：尺子下面是真的刻线，一条刻线一个知识点，数标在长刻线下面；
// - ruler-readout：尺子下面什么都没有，量出来的数写在尺子右边。
//
// 第二轮：每一档装得下多少写在选项自己身上，菜单里没有说明文字。
// - ruler：三档排成一把尺子，哪一档装得多哪一段就长，下面是刻度；
// - tiles：三档并排，每档一张小小的知识地图，只有图和名字；
// - spec：三行的列表，每行后面写着这一档有多少个知识点。
//
// 第一轮：菜单里另有一句话说明这一档（见 courseVolumeGuide.ts）。
// - map：三档并排，每档一张小小的知识地图；
// - dots：四十个点的点阵，亮着的是这一档装得下的知识点；
// - range：三行的列表，每行一条画在同一条轴上的横条和一组数；
// - examples：左边三档，右边举两门这么大的课。
//
// 最早的两种只有档位的名字：
// - list：三档单选的列表；
// - slider：三档滑杆。
export type CourseVolumeMenuVariant =
  | 'ruler-ticks'
  | 'ruler-readout'
  | 'ruler'
  | 'tiles'
  | 'spec'
  | 'map'
  | 'dots'
  | 'range'
  | 'examples'
  | 'list'
  | 'slider'

// 课程体量入口：选这门课要多大，具体长什么样由 `variant` 决定。
export function CourseVolumeMenu({
  onValueChange,
  value,
  variant,
}: {
  onValueChange: (value: CourseVolume) => void
  value: CourseVolume
  variant: CourseVolumeMenuVariant
}) {
  if (variant === 'ruler-ticks') {
    return <CourseVolumeTickRulerMenu value={value} onValueChange={onValueChange} />
  }
  if (variant === 'ruler-readout') {
    return <CourseVolumeReadoutRulerMenu value={value} onValueChange={onValueChange} />
  }
  if (variant === 'ruler') {
    return <CourseVolumeRulerMenu value={value} onValueChange={onValueChange} />
  }
  if (variant === 'tiles') {
    return <CourseVolumeTilesMenu value={value} onValueChange={onValueChange} />
  }
  if (variant === 'spec') {
    return <CourseVolumeSpecMenu value={value} onValueChange={onValueChange} />
  }
  if (variant === 'map') {
    return <CourseVolumeMapMenu value={value} onValueChange={onValueChange} />
  }
  if (variant === 'dots') {
    return <CourseVolumeDotsMenu value={value} onValueChange={onValueChange} />
  }
  if (variant === 'range') {
    return <CourseVolumeRangeMenu value={value} onValueChange={onValueChange} />
  }
  if (variant === 'examples') {
    return <CourseVolumeExamplesMenu value={value} onValueChange={onValueChange} />
  }
  if (variant === 'slider') {
    return <CourseVolumeSliderMenu value={value} onValueChange={onValueChange} />
  }
  return <CourseVolumeListMenu value={value} onValueChange={onValueChange} />
}
