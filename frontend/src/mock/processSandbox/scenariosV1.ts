import type { ProcessSandboxScenarios } from './playback'

// [sandbox] 运行流程调试页 V1 的示例文案，只服务样式预览。
// 步骤的名称、内容和先后都是编的，不代表后端会下发什么。
//
// 这是最初的一版，原样留着做对比：标题后面带补充，汇总报步数，有的地方用中点做分隔。
export const PROCESS_SANDBOX_SCENARIOS_V1: ProcessSandboxScenarios = {
  answer: {
    question: '拉格朗日乘数法里，为什么极值点上两个梯度要平行？',
    summary: {
      running: '正在查找资料',
      done: '查找了资料，共 3 步',
      error: '查找了资料，1 步失败',
    },
    planned: false,
    steps: [
      {
        id: 'think',
        running: '正在思考',
        done: '思考了 4 秒',
        detail: {
          type: 'text',
          text:
            '问的是梯度为什么平行，不是怎么算。可以从等高线讲：沿着约束曲线走，目标函数的值一直在变；' +
            '到了极值点，往两边再走一小步都不会更大，说明约束曲线在这里和等高线相切。' +
            '相切就是法线方向相同，而梯度正好是法线方向。\n\n' +
            '先找一两份讲几何解释的资料核对说法，再看知识库里有没有可以引用的笔记。',
        },
        streams: true,
      },
      {
        id: 'search',
        running: '正在搜索网页：拉格朗日乘数法 几何解释',
        done: '搜索了网页：拉格朗日乘数法 几何解释',
        description: '3 个结果',
        detail: {
          type: 'links',
          links: [
            {
              title: '拉格朗日乘数 - 维基百科',
              url: 'https://zh.wikipedia.org/wiki/拉格朗日乘数',
            },
            {
              title: 'Lagrange multiplier - Wikipedia',
              url: 'https://en.wikipedia.org/wiki/Lagrange_multiplier',
            },
            {
              title: 'Multivariable calculus | Khan Academy',
              url: 'https://www.khanacademy.org/math/multivariable-calculus',
            },
          ],
        },
        defaultOpen: true,
      },
      {
        id: 'knowledge',
        running: '正在查找知识库',
        done: '查找了知识库',
        description: '2 份资料',
        detail: {
          type: 'tags',
          tags: ['多元函数极值.pdf', '高数下册笔记.docx'],
        },
      },
    ],
    runningAt: 1,
    failure: {
      at: 2,
      title: '查找知识库失败',
      reason: '知识库暂时连接不上，这一步已跳过。',
      reply:
        '知识库这次没有查到，下面的解释只依据搜索到的资料。\n\n' +
        '在极值点上，约束曲线和目标函数的等高线**相切**，所以两个梯度平行。',
    },
    answer:
      '在极值点上，约束曲线和目标函数的等高线**相切**，所以两个梯度平行。\n\n' +
      '沿着约束曲线走的时候，目标函数的值一直在变。如果在某一点上曲线还穿过等高线，往前或往后走一步，' +
      '函数值就会变大或变小，这一点就不是极值。只有曲线和等高线相切时，往两边走函数值都不再增加。\n\n' +
      '梯度总是垂直于自己的等高线。两条线相切，法线方向相同，于是：\n\n' +
      '$$\n\\nabla f = \\lambda \\nabla g\n$$\n\n' +
      '这里的 λ 只是两个梯度长度的比例，方向已经由「相切」定下来了。',
  },
  course: {
    question: '帮我生成一门线性代数入门课，每周一三五学，一个月学完。',
    summary: {
      running: '正在生成课程',
      done: '生成了课程，共 4 步',
      error: '生成课程中断，1 步失败',
    },
    planned: true,
    steps: [
      {
        id: 'draw-map',
        pending: '梳理知识地图',
        running: '正在梳理知识地图',
        done: '梳理了知识地图',
        description: '14 个知识点',
        detail: {
          type: 'tags',
          tags: [
            '向量',
            '线性组合',
            '张成空间',
            '线性相关',
            '矩阵乘法',
            '线性变换',
            '行列式',
            '逆矩阵',
            '秩',
            '线性方程组',
            '基与维数',
            '特征值',
            '特征向量',
            '对角化',
          ],
        },
        defaultOpen: true,
      },
      {
        id: 'cross-check',
        pending: '核对知识地图',
        running: '正在核对知识地图',
        done: '核对了知识地图',
        detail: {
          type: 'text',
          text: '补上 1 个前置知识点「线性相关」；「基」和「维数」合并成一个知识点。',
        },
      },
      {
        id: 'syllabus',
        pending: '编排课表',
        running: '正在编排课表',
        done: '编排了课表',
        description: '3 章 · 12 节课',
        detail: {
          type: 'text',
          text:
            '第一章 向量与空间 · 4 节\n' +
            '第二章 矩阵与线性变换 · 5 节\n' +
            '第三章 特征值与对角化 · 3 节',
        },
      },
      {
        id: 'schedule',
        pending: '排进日程',
        running: '正在排进日程',
        done: '排进了日程',
        description: '每周一三五 · 共 4 周',
      },
    ],
    runningAt: 2,
    failure: {
      at: 2,
      title: '编排课表失败',
      reason: '课表没有通过检查：有 2 节课用到了还没讲过的知识点。',
      reply: '编排课表这一步没有成功，知识地图已经保留。可以重试，我会从编排课表接着做。',
    },
    answer:
      '课程「线性代数入门」生成好了：3 章、12 节课，从向量和线性组合讲起，最后到特征值与对角化。\n\n' +
      '按你定的每周一、三、五，一共 4 周学完。',
  },
}
