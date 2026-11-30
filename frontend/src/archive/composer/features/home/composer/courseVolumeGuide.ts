import { type CourseVolume } from '@/archive/composer/features/home/composer/courseVolume'

// 每一档体量有多大：给体量菜单里的图和说明用。

// 一门课最多有多少个知识点（深度那一档的上限）。
export const MAX_COURSE_POINTS = 40

// - points：这一档的知识点总数，含两端。和后端建课用的是同一组数
//   （backend/services/product_params.py 里的 COURSE_BUILDER.volume_point_ranges）。
//   建课接口接上之前先照抄在这里；接上之后改成从后端拿，不要两边各留一份。
// - scope：这么多知识点够学多大的东西，接在「够」字后面读。
// - examples：这么大的课举两个例子。
export const COURSE_VOLUME_GUIDE: Record<
  CourseVolume,
  { points: { min: number; max: number }; scope: string; examples: [string, string] }
> = {
  light: {
    points: { min: 5, max: 10 },
    scope: '弄懂一个专题',
    examples: ['贝叶斯定理', '二叉树的遍历'],
  },
  medium: {
    points: { min: 11, max: 20 },
    scope: '入门一个领域',
    examples: ['线性代数入门', 'Python 编程基础'],
  },
  deep: {
    points: { min: 21, max: 40 },
    scope: '系统学完一门课',
    examples: ['微积分速成', '数据结构与算法'],
  },
}

// 「5–10 个知识点」：写在选项上的数量。
export function courseVolumePointsRange(volume: CourseVolume): string {
  const { min, max } = COURSE_VOLUME_GUIDE[volume].points
  return `${min}–${max} 个知识点`
}

// 「5 到 10 个知识点」
export function courseVolumePointsText(volume: CourseVolume): string {
  const { min, max } = COURSE_VOLUME_GUIDE[volume].points
  return `${min} 到 ${max} 个知识点`
}

// 「5 到 10 个知识点，够弄懂一个专题。」
export function courseVolumeSentence(volume: CourseVolume): string {
  return `${courseVolumePointsText(volume)}，够${COURSE_VOLUME_GUIDE[volume].scope}。`
}
