# Learn Space Design Draft

> 分支 `user-trajectory` · 2026-11-29 · 状态：草稿 + UI 原型写作计划
> 来源：`D:\github projects\OITS Repo\The-Throes\相关笔记\Lemma AI\learn space 新方案草稿 1016_11_28.md`
> 原文照搬，只把 Obsidian 图片引用换成仓库内相对链接；4 张图在 `assets/learn-space-draft/`。
> 这轮只写设计。**不关闭** `docs/planning/vision-gaps.md` 的 C6 / C7 / C8，写作时拿它们当约束。

---

## 1 原始草稿

### Learn Space 的愿景

**A space to learn, think, and wander.**

We believe learning is more than the acquisition of knowledge. It is a lifelong process of discovering interests, questioning assumptions, connecting ideas, and continuously reconstructing one's understanding of the world.

Lemma AI creates a personal learning space that grows alongside its learner. It remembers not only what you have learned, but also what you wonder about, what you are trying to understand, and how your thinking evolves.

Through structured learning and open-ended exploration, Lemma helps people move beyond predefined curricula and discover their own intellectual paths.

**Not just helping people learn more, but helping them discover more to learn.**


我认为，Lemma AI Learn Space 的核心不是一个 AI 教育工具，而是一个以 Learner 为中心、能够同时支持现实目标实现与长期认知成长的个人学习环境。

它需要解决两种不同的需求：一是用户知道自己想要什么，例如期末考试取得 90 分、掌握西班牙语或完成某项研究，Lemma AI 需要能够理解目标、评估当前水平、制定学习策略、组织课程与练习，并根据学习表现持续调整，最终帮助用户取得可验证的成果。二是用户并不知道自己想学什么，只是对世界中的某些事物感到好奇，Lemma AI 需要帮助他探索、发现联系、形成新的兴趣。这两种需求不是对立的：明确目标可以引发探索，探索也可以产生新的目标。

Learn Space 由三种视角构成：

1. **Grid View（原 Dashboard）**：空间的概览与入口。帮助用户快速理解当前的学习状态、目标、课程、资料和重要活动。
    
2. **Canvas View（原 User Trajectory）**：学习轨迹的可视化。呈现用户的知识、兴趣、问题、探索路径及其相互联系，让用户能够回顾和理解自己的认知发展。
    
3. **Wandering Mode（原 Focus Mode）**：用户实际投入时间最多的日常学习与探索环境。
    

我想特别强调第三种视角。漫游模式绝不是一个简单的 AI 聊天窗口，也不只是我之前描述的好奇心探索循环。既然它是用户时间占比最长的模式，它实际上承担着 Learn Space 的主要交互与体验责任。用户会在这里学习课程、阅读材料、提出问题、与 Agent 讨论、进行练习、发展想法，也会在明确目标与自由探索之间不断切换。

因此，它既需要支持深度专注，也需要支持自然的上下文切换；既要让用户能够沿着一条学习路径持续深入，也要允许用户随时偏离、联想和发现新的方向。它应该具有自己的交互节奏，而不是把所有事情都压缩成聊天消息。

三个视角实际上是同一个学习空间的不同观察方式：Grid 帮助用户了解现在，Canvas 帮助用户理解自己如何走到现在，而 Wandering 帮助用户继续前进。

**最终，Lemma AI 希望实现的不是让用户在 AI 的帮助下完成更多课程，而是让每个人拥有一个能够帮助自己实现目标、持续积累知识，并不断发现新可能性的个人认知环境。**

### 概览

Learn Space 分为了三种模式，也叫做三种视角，
分别是网格，画布和漫游（分别对标到之前的dashboard，用户轨迹页面和Focus Mode）

同一个 Grid 系统能够根据 Learner State 调整模块的优先级、内容和占比

### 网格模式

以下是我规划的几种页面导向（再在这个导向之内自定义）：
**Goal-oriented**
**Exploration-oriented**
**Reflection-oriented**

![三种导向的空间逻辑](assets/learn-space-draft/grid-orientations.png)

![三种导向的维度对比](assets/learn-space-draft/grid-dimensions.png)

### 画布模式

### 漫游模式

泡泡地图上标记的是不同的元素，有文件，有聊天，我们的第一个人物是明确这个

##### 方案一 色块

![漫游模式色块方案](assets/learn-space-draft/wandering-colors.png)

这个页面的组块可以随意拖拽，并会有果冻般的碰撞感

##### 方案二 插画

这个插画设计方案就是用一个专门的管线来生成封面图片，这个封面就是给一个话题准备的，比如说线性代数的某个章节，或者是西班牙语的某个咖啡店，而这个封面的内容并不是知识的内容，而是一个极具个性风格的场景

目前选择的风格是：**Wax Pastel & Gouache**

![漫游模式插画方案](assets/learn-space-draft/wandering-illustration.png)

这部分需要单独搭建一个管线，用于插画的生成

##### 功能详解

双击一个组块，就可以进入详细界面（真正的漫游模式）

### 架构

第一层:直接和用户交互

第一个是用户状态，感知这个状态，感知有很多个数据源作为输入，其中一个就是鼠标，比如说用户随便拖动鼠标，或者一直在某个地方转圈进行相应的特征的模式识别

第二层:
作为数据源

短期状态

这个短期状态就是一个学习空间所保留的独特的信息，这个信息对用户接下来的学习非常有帮助，但是放进长期信息可能会成为污染样本

长期状态
思维偏好

第三层:
作为监控层

第一个监控层就是原认知调节，相当于是判断下一步应该学什么

---

## 2 UI 原型板块：写作计划

每节写出**界面上能指到的东西**：模块名、位置、点哪里、看到什么、什么情况下变。
不写「智能」「个性化」「无缝」这类词。

| # | 板块 | 要写的内容 | 素材 | 写完的判据 |
|---|---|---|---|---|
| P1 | Grid 三种导向 | Goal / Explore / Reflect 各一屏。逐格列模块名、上下顺序、占比；照两张图补全「时间方向 / 核心内容 / 主要价值 / 视觉重心」表 | `grid-orientations.png`、`grid-dimensions.png` | 三套布局各一张线框；每张的模块能在表里逐条对上 |
| P2 | Grid 切换规则 | 什么条件进哪种导向；同一模块在三套里换位置还是换内容；没有数据时空态长什么样 | Learner State 现有字段（`backend/ai/free_course/learner_state.py` 等） | 每条规则写成「字段 → 界面变化 → 一个具体例子」；查不到字段就写「未落库」，不编 |
| P3 | Canvas 板块 | 草稿这节是空的。补：节点几种、连线表示什么、有没有时间轴、点节点回到哪里；和 `/preview/user-trajectory` 的关系（沿用还是另起） | 现有 `features/user-trajectory/`、C6 / C8 | 一屏线框 + 5 个交互；标明哪些用现有 `canvasLayout.ts` / `marks.tsx`，哪些是新的 |
| P4 | Wandering · 泡泡地图 | 色块 / 插画二选一；元素类型（文件、聊天、…）；拖拽、果冻碰撞；右侧「在想什么？」「切换视角的地方」归谁 | `wandering-colors.png`、`wandering-illustration.png` | 一张主屏线框 + 进入/返回两级交互；风格 decision 单独一句写明 |
| P5 | Wandering · 详情层 | 双击组块后那一屏：内容、练习、Agent 讨论、退出后回到哪里；和 `/preview/focus-activity` 的关系 | 现有 `focus-activity` 原型 | 一条 5 步用户路径，每步一个界面名 + 一个可观察状态 |
| P6 | 插画生成管线 | 只对插画方案写：输入是话题（章节 / 场景），输出是封面；风格 Wax Pastel & Gouache；图里不画知识；生成失败怎么办 | `wandering-illustration.png` | 一组输入输出示例 + 未定项（谁生成、存哪里、多久生成） |
| P7 | 三视角切换 | Grid → Canvas → Wandering 三条路径；返回时哪些状态保留、哪些重置 | 草稿 §概览 | 三条路径图；保留/重置列成两张清单 |
| P8 | 架构三层 | 输入（鼠标等行为）、短期状态、长期状态、元认知监控。每层写清存哪、被哪个界面读 | 草稿 §架构；现有 state / hint 相关表 | 每层 2–3 个真实字段或表名；没有就写「无生产调用方」 |

### P4 细化 · 泡泡地图的果冻手感

手感目标一句话：**捏着一块果冻在桌面上挪，不是拖一个窗口。**

#### 手感拆成四个可调参数

手感不是「动画好看」，是四个数字。先取一组默认值，后面按截图调。

| 参数 | 默认值 | 它决定什么 |
|---|---|---|
| 跟手弹簧（stiffness / damping） | 170 / 18 | 松手后多久停、会不会晃两下 |
| 落后距离 | 4–12px | 拖动时泡泡比指针慢多少，果冻感的第一来源 |
| 挤压形变 | 8–12% | 两块靠近时沿碰撞轴压扁多少 |
| 回弹次数 | ≤ 1 次 | 松手后最多弹一下，不是弹簧玩具 |

#### 四个场面（写实现前先对齐）

1. **拖起来**：按住泡泡，指针走 60px，泡泡中心落后 4–12px 跟上；松手 250–400ms 内停住，最多回弹一次。
2. **碰上**：把「线性代数讲义」推向「错题统计」，靠近到 ~24px 时讲义沿碰撞轴压扁 8–12%，错题统计被推开 8–16px 后弹回；松手后两块不重叠。
3. **甩出去**：快速一甩，泡泡滑行衰减，800ms 内停；不出画布，撞墙沿墙压扁一次。
4. **安静时**：hover 轻微放大 1.02；抓起 1.04；静止时完全不动（不呼吸、不浮动）。

#### 实现层（原型阶段）

- 不加新依赖。现有依赖里没有 spring/动画库；手感用自写 spring-damper（`requestAnimationFrame` + 位置/速度/形变三状态），装进 `useJellyDrag`。
- 拖拽起手沿用现有 4px 阈值思路（`workspace/WorkspaceCanvas.tsx` 的 pointer 事件做法），但**物理层是新写的**，不复用它的直线位移逻辑。
- 形变用 `transform: scale/skew`，**不改 width/height** —— 改布局会让碰撞检测跟着抖。
- 原型入口单独开 `/preview/wandering-jelly`，不动 `/preview/learn-space-modes` 的纯骨架屏。
- 状态只活在页面里，不落库。

#### 分四步做，每步一条可观察判据

| 步 | 做什么 | 判据（可观察） |
|---|---|---|
| 1 跟手 | 弹簧拖拽，单泡泡，无碰撞 | 拖 60px，松手 500ms 后泡泡中心与指针距离 < 2px；800ms 内速度归零 |
| 2 碰撞 | 两泡泡推开 + 沿轴压扁 | 松手后 AABB 无重叠；形变在截图中可见；400ms 内回静止 |
| 3 边界与惯性 | 画布边界 + 甩动衰减 | 甩出不出界；撞墙压扁一次；无永久形变 |
| 4 微交互 | hover / 抓起 / 静止三态 | 三态各有可断言的类名或属性；静止时零动画 |

验证都用 CDP 真按真拖（`Input.dispatchMouseEvent` 的 pressed → moved → released），不用 `el.click()`。
截图逐阶段留档，形变那一帧必须亲眼看。

#### 先拍

1. 泡泡形状：圆角矩形（现在是这个）还是真圆形。
2. 松手要不要就近吸附对齐 —— 现在的方案是**不吸附**，停在哪就是哪。
3. 碰撞是「推开对方」还是「自己让路」—— 现在的方案是**推开对方**，被碰的那块也有重量。

### 写作顺序

| 批次 | 先写 | 产出 |
|---|---|---|
| 1 · 骨架 | P1、P3、P4 | 三视角各一张线框；Canvas 和泡泡地图不再空着 |
| 2 · 交互 | P2、P5、P7 | 切换条件、双击进详情、跨视角返回路径 |
| 3 · 机制 | P6、P8 | 插画管线边界；状态字段清单 |

每批写完：把「未定项」留在文档里，不猜答案。下一批开工前先拍上一批的未定项。

### 待拍

1. Wandering 主视觉：色块还是插画。选插画，P6 才开工。
2. Canvas：沿用 `/preview/user-trajectory`，还是按新方案另起原型。
3. Grid 三导向：用户手选，还是 Learner State 自动切。
4. 短期状态、元认知监控落到哪张表。仓库里现在没有对应关系。

### 本轮不做

不接后端、不改生产路由、不建插画管线代码、不把原型转正。
先做的只有三模式切换骨架；P1–P8 的内容仍未写。

---

## 3 实现记录

2026-11-29 · 三模式切换骨架：

- 入口：`/preview/learn-space-modes?mode=grid|canvas|wandering`。只切模式，三屏都是占位块。切换器是右上角的小胶囊，不占整行。
- 代码：`features/learn-space-modes/`（模式常量 + 呈现层 + 单测）· `pages/LearnSpaceModesPreviewPage.tsx`（URL ↔ props）· `previewRegistry.tsx`（评审入口）。
- 未替换 `/preview/learn-space-grid`、`/preview/space-canvas`、`/preview/user-trajectory`。三条老入口各验各的。
- 验证：tsc / eslint / 单测 / vite build 通过；CDP 真点 tab 10 条断言全过；截图 `.logs/shots/learn-space-modes-{grid,canvas,wandering,narrow}.png` 已亲眼看。
