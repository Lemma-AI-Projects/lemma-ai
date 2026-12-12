# P1 · 证据扩展与复习

对应 `learner-state-design.html` §12 的 P1（4 周）：「attempt/delay/transfer 字段；陈旧度 + 复习队列；inspector 只读」，门禁是「复习队列可解释；不误伤当前线程」。

这篇记录执行结果与决定，不重复设计稿。

## 1. 做了什么

| 文件 | 作用 |
|---|---|
| `backend/ai/knowledge_review.py` | 复习队列的纯核心：`interval_for` + `build_review_queue`。零依赖，不写状态。 |
| `backend/services/knowledge_review_service.py` | 适配层：走 `knowledge_service.compute_state`（与 brief/structure 同一条推导路径），映射线上契约。 |
| `backend/api/v1/knowledge.py` | 新增 `GET /knowledge/review/queue?projectId=&limit=`。 |
| `backend/schemas/knowledge.py` | `ReviewItemOut` / `UnschedulableOut` / `ReviewQueueOut`。 |
| `backend/scripts/learner_state_review.py` | CLI：快照模式（无需 DB / 依赖）+ 数据库模式。 |
| `backend/tests/ai/test_knowledge_review.py` | 13 个用例。 |
| `backend/scripts/check_knowledge_core.py` | 统一入口，现跑 101 个纯核心用例（核心 42 + 审计 46 + 复习 13）。 |
| `backend/ai/knowledge/state.py` | `Evidence` 增加 `attempt_no / transfer / elapsed_ms / hint_level`；`_collapse_attempts` 使「一次尝试只算一条」；`KnowledgeState.duplicate_attempts` 让合并可观测。 |
| `backend/models/knowledge.py` + `alembic/versions/b8e1c4a90f21_*.py` | `knowledge_evidence_features` 表（1:1，`evidence_id` 即主键）+ 缺失行的语义 + **顺手合并了两个迁移头**。 |
| `backend/services/knowledge_inspector_service.py` + `GET /knowledge/items/{id}` | 单项只读 inspector：状态、计入与不计入的证据、先修与依赖、复习到期。 |

## 1.5 特征为什么是侧表，不是五个列

`attempt_no` / `transfer` / `elapsed_ms` / `hint_level` 放进 `knowledge_evidence_features`，`evidence_id` 直接做主键。理由不是范式，而是**语义**：`transfer=false` 是一句断言（「这次是重做原题」），`transfer=null` 是沉默（「没人说过」）。列做不到这个区分，行可以 —— 老证据没有这一行，读者必须读成「未知」，而不是默认值。

`transfer` 在核心与库里都是三态（`bool | None`），一路到折叠都不降级成 `False`。`delay_hours` 故意不存：它是这一行的 `created_at` 减上一行，属于流上的函数；存下来就是第二个真相源。

## 2. 三个决定，以及为什么

### 2.1 延迟（delay）不落库，从证据流算

设计稿 §05 把 delay 列成证据维度之一。但它完全可以由 `created_at` 的差值导出——而**存一份会漂移的副本**，正是这份设计反复拒绝的那种「把派生值当真相」。所以延迟在需要时计算（目前用于间隔，未来用于校准），没有新增列。

`attempt_no` 与 `transfer` 不同：它们是**当时才知道、事后无法重建**的事实，必须落库。这部分尚未做，见 §5。

### 2.2 间隔阶梯是一个元组，不是一条曲线

`REVIEW_INTERVAL_DAYS = (7, 30, 90)`：1 条证据 7 天、2 条 30 天、3 条以上 90 天。**不做插值**——没有证据支撑一条曲线，平滑函数只会暗示一个没人测过的精度。设计稿自己也说这三个数是「可被数据校准的默认值」。

### 2.3 队列是纯读，出口只有新证据

`/review/queue` 没有「标记已复习」「移除」「降级」任何写操作。§07 的「不打断当前线程」就靠这个：路由里没有任何推送调用，读它不会改变任何东西。唯一的出口是写一条新证据——通过 §07 的复测，通过则更新 `last_confirmed_at`，失败则由负证据优先自行降级。

## 3. 两个必须显式暴露的不对称

**无法排期（unschedulable）。** 由先修闭包推出 mastered、但从没被确认过的项，没有 `last_confirmed_at`，也就没有「到期」可言。它们被单独列出并说明原因，而不是被丢掉——一个隐藏自己排不了的项的队列，看起来是完整的。

**超出上限的到期项（deferred）。** 今日上限 8（§07）。超出的数量照报，界面才能说「还有 N 项」，而不是暗示今天做完了。

## 4. 验证到了哪一步

- `python scripts/check_knowledge_core.py` → **101/101 passed**（核心 42 + 审计 46 + 复习 13）。
- 按 `PORTABLE.md` 拷到临时目录，快照模式跑通。demo 五项链、四条边，证据分别为 40/45+40/5/20 天前，输出顺序：

  ```
  1. 矩阵基础   过期 33 天（间隔 7）· 依赖 1 · 分数 66.0
  2. 线性无关   过期 10 天（间隔 30）· 依赖 1 · 分数 20.0
  3. 对角化     过期 13 天（间隔 7）· 依赖 0 · 分数 13.0
  无法排期：特征向量（由先修关系推出，没有确认时间）
  ```

  三件事在这一屏里同时被证明：间隔随证据条数升级（线性无关 2 条 → 30 天，过期 10 天仍排在过期 13 天的对角化前面）；乘性优先级让「被依赖的旧项」压过「更旧但没人依赖的项」；推断项没有被编造日期。

## 5. P1 的状态：工程完成，验证分层

已完成并有测试覆盖（101 个纯核心用例）：

- 复习队列（纯核心 + 服务 + 路由 + CLI）
- `attempt_no` 的折叠规则与全部 P1 维度在快照里的往返
- 审计切面、冷启动先验、决策信息量

已完成但**只能靠真库验证**（本机无 `.env` / 无依赖）：

- `knowledge_evidence_features` 表 + 迁移 + 写入口透传 + `to_domain` 读回
- `GET /knowledge/items/{id}` inspector
- `knowledge_service` / `coordinator_service` 里所有新读路径

未做：

1. **界面**：队列与 inspector 的前端。
2. **`POST /state/correct`**（用户异议）：§12 把 P1 定为「inspector 只读」，异议是写证据，需要先定义「一条异议值多少」。
3. **难度参数**：`build_review_queue(difficulty={...})` 留好了钩子，等 P2 的 `item_instance`。
4. **`evidence_feature` 的写入方**：目前只有 `POST /knowledge/evidence` 会带这些字段；agent 的 `record_evidence` 工具仍不提供 `attempt_no`/`transfer`，所以会话里产生的证据永远是「未陈述」。这是有意留的：工具要不要暴露「这是第几次尝试」是产品决定，不是管道问题。

## 6. 顺手修掉的一个仓库问题

`alembic/versions` 原本有**两个头**：`a3b4c5d6e7f8`（coordinator_decisions）与 `b2c3d4e5f6a7`（course_project）都是叶子，`alembic upgrade head` 在这个分支上会直接报「multiple heads」。新迁移 `b8e1c4a90f21` 的 `down_revision` 写成二元组，既建了表也把链合回单头。之后 `upgrade head` 可以正常跑。

## 7. 一个待决问题

设计稿说「复测通过 → 更新 last_confirmed」，但没说**复测本身用什么题**。目前 `transfer` 还没落库，队列无法区分「原题重做」与「同构新题」——而这两者的证据强度差别正是 §05 的核心。这是一个 P1 与 P2 之间的缺口，不是 bug，但会直接影响 P3 的 Brier：只重做原题的复测会把状态校准得过于乐观。
