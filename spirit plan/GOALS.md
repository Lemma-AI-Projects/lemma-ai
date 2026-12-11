# Spirit Plan · Learn Space 后端组件目标

范围：除 S3（Learner State，另见 `learner-state-design.html`）外，运行时需落地的组件。
来源：`learn-space-master-plan.html` §08「17 个组件，一条主线」与 Learner State 文档「后端组件全表」。

## State · 记住

- S1 事件日志落成 append-only，不可变、受同意约束
- S2 片段状态做片段内权威
- S4 记忆存「经历过什么」，可引用可重放
- S5 课程图建模
- S6 工件建模

## Perception · 理解

- P1 工件分析只读推导，不写用户内容
- P2 证据抽取带来源与时间
- P3 结果评估落服务端判分

## Cognition · 决定

- C1 上下文装配
- C2 控制器决定「下一步做什么」
- C3 活动运行时拥有「现在在哪」
- C4 Agent 只执行有界任务
- C5 工件操作统一承接写入

## Cross-cutting · 约束

- X1 政策与同意
- X2 溯源与审计
- X3 评估与实验

## Platform · 平台

- A1 网关记账、限并发
- A2 worker 调度
- A3 沙箱隔离
- A4 状态同步
- A5 身份
- A6 导出

## 硬边界

- S3 只读 S1/S2/S5/S6 与 P2 证据
- S3 输出给 C1/C2/C3，不写事件/工件/记忆
- S4 与 S3 永不互相写入
- 状态是纯函数，缓存只是性能不是真相
- 确定性服务负责状态，LLM 只做解释与生成

## 现状

以上是规划，非现状。main-v5 后端尚无 17 组件的完整实现，落地前先对照 `learn-space-master-plan.html` §C「与现有代码的衔接」。
