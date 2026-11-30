// 课程体量：决定自由课程生成多少章节、单元和课时。
export type CourseVolume = 'light' | 'medium' | 'deep'

// 用户不做选择时使用的体量。
export const DEFAULT_COURSE_VOLUME: CourseVolume = 'medium'

export const COURSE_VOLUME_OPTIONS: { value: CourseVolume; label: string }[] = [
  { value: 'light', label: '轻度' },
  { value: 'medium', label: '中度' },
  { value: 'deep', label: '深度' },
]

// 每一档的知识点总数，含两端。和后端建课用的是同一组数
// （backend/services/product_params.py 里的 COURSE_BUILDER.volume_point_ranges）。
// 建课接口接上之前先照抄在这里；接上之后改成从后端拿，不要两边各留一份。
export const COURSE_VOLUME_POINTS: Record<CourseVolume, { min: number; max: number }> = {
  light: { min: 5, max: 10 },
  medium: { min: 11, max: 20 },
  deep: { min: 21, max: 40 },
}

// 下巴胶囊上的一句话状态：未改动时显示「默认体量」，改动后显示所选档位。
export function courseVolumeSummary(volume: CourseVolume): string {
  if (volume === DEFAULT_COURSE_VOLUME) {
    return '默认体量'
  }
  const option = COURSE_VOLUME_OPTIONS.find((item) => item.value === volume)
  return `${option?.label ?? ''}体量`
}
