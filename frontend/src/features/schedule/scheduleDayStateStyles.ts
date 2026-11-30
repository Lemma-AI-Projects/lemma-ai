// 左栏里「这一天没有任务」「这一天都做完了」两种状态共用的字。
// 一大一小两行：上面一行是结论，字大一号、字距收紧，和月历的月份标题是同一种写法；
// 下面一行是补充，小一号的深灰。只有一行同样大小的黑字会显得单调。
export const DAY_STATE_HEADLINE_CLASS_NAME =
  'text-[17px] leading-6 font-medium tracking-[-0.015em] text-zinc-950'
export const DAY_STATE_NOTE_CLASS_NAME = 'text-[13.5px] leading-5 text-zinc-600'

// 放在整栏中间、略微靠上：正中间看上去会偏低。
export const DAY_STATE_CENTERED_CLASS_NAME =
  'flex flex-1 flex-col items-center justify-center pb-16 text-center'
