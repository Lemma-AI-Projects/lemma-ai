# P0 · 数据审计与重放

对应 `learner-state-design.html` §12 的 P0（3 周）。P0 原文的交付是「现有证据的覆盖率、稀疏度、重复率；KST-3 基线指标；构念地图定稿」，门禁是一句话：

> 能回答「每条状态有几条证据、多久没确认」。

这篇记录的是执行结果，不是计划。计划在 `learner-state-design.html`。

## 1. 做了什么

| 文件 | 作用 |
|---|---|
| `backend/ai/knowledge_audit.py` | 纯度量核心。审计证据、覆盖率、稀疏度、陈旧度、重放基线、不变量。零依赖，不推导新语义，不写任何东西。 |
| `backend/services/knowledge_audit_service.py` | 只读适配层：库表 → 审计记录；单作用域与全量作用域两种视图。**不经过 `compute_state`**，因为那条读路径会写 `counterexample_count`。 |
| `backend/scripts/learner_state_audit.py` | CLI。数据库模式、快照模式、`--dump-snapshot` 三种入口。 |
| `backend/scripts/check_knowledge_core.py` | 无框架、无 pytest、无数据库地跑完纯核心的全部测试集（按 `PORTABLE.md` 的空父包手法）。 |
| `backend/tests/ai/test_knowledge_audit.py` | 覆盖上面每一条口径的用例（现 46 个，与核心/复习共 101 个）。 |
| `backend/scripts/learner_state_review.py` | 复习队列 CLI（P1 的入口，顺手把 P0 的验收也做成了可读输出）。 |
| `spirit plan/CONSTRUCT-MAP.md` | 构念地图定稿：六类各自进哪一阶段、与掌握度的隔离线。 |

## 2. 门禁怎么被回答

每个作用域输出八行 `headline()`（P1 起多了「冷启动先验」和「决策信息量」两行），再加一张逐项表：

- **逐项**：`value · origin · evidence_count · days_since_confirmed · label`。这四件事正好是 `ItemStateOut` 已经在传的，加上一个现在任何界面都给不出的「多久没确认」。
- **覆盖**：`observed`（自己记录得出的）/ `inferred`（先修闭包推出的）/ `unassessed`（没结论）三分，不是「掌握率」。
- **稀疏**：按 `ItemStatus.evidence_count`（推导**接受**的条数）算 中位/p90/最大；另有一个 `unassessed_with_evidence`，数的是「有记录但一条都没算数」的项 —— 这两种「稀疏」原因不同，合并就把 bug 藏了。
- **重复**：两条检测。同一 `decisionId`/`kind:id` + 同一 item 出现两次 = 同一步被写了两次（bug）；同一 item、同一结论相隔 < 5 分钟 = 一个瞬间被记了两次（循环）。两条不同来源在 5 分钟内给出一致结论，不算重复。
- **陈旧**：中位/p90/最久/超 90 天数量。由结构推出、从没被确认过的项单独计数，不给它编一个日期。
- **重放**：三值模型的真基线。`mastered→1.0`、`not_mastered→0.0`、`unassessed→弃权`；预测只用**严格更早**的证据（按时间，不按输入顺序）。
- **切面**：`all / cold_start / sparse / abstained / mastered / not_mastered / outer_fringe`。冷启动给的是**成功率**而不是准确率（那里状态按设计弃权，准确率无定义），并带 Wilson 95% 区间。
- **决策信息量**：`mastered` 成功率 − `outer_fringe` 成功率。接近 0 说明状态分不出「准备好了」和「已经会了」，此时「下一步」没有依据。两侧各 ≥10 个事件才报结论，否则是噪音。

## 3. 重放的三个诚实点

1. **弃权不是免费的。** `brier_all` 给每个事件都打分，弃权的用 prevalence 代打。全弃权的模型只会拿到气候基线，不能靠不回答变好看。
2. **ECE 是退化的。** 0/1 预测只有两个箱，ECE 就等于各箱「预测率与观测率之差」的加权和。照报 —— P3 的门槛写的是这个数，装作没有它只会把差距藏起来。
3. **超过 2000 个事件就拒绝重放**，不做前缀采样。截断的会是一个有偏样本，宁可不给。

## 4. 不变量（顺带被变成可测的）

`deterministic` / `lower_set` / `orphan_observed` / `drop_all_insensitive` 四项在每次审计里都跑：

- `orphan_observed`：被标为直接观测、却没有任何属于它自己的可计数记录。必须是 0。
- `drop_all_insensitive`：删掉某一项**全部**记录后，值与来源**都没变**。必须为 0。
  - 之所以要一起比来源：只比值会放行「靠下游观测撑住的 mastered」，那条结论的 `observed` 标签底下其实什么都没有。

## 5. 验证到了哪一步

- `python scripts/check_knowledge_core.py` → **101/101 passed**（本机无 SQLAlchemy / pytest / 数据库；核心 42 + 审计 46 + 复习 13，三个套件同一个入口）。
- 按 `PORTABLE.md` 把 `ai/knowledge` + `knowledge_audit.py` + `knowledge_review.py` + 两个 CLI 拷到临时目录（空 `ai/__init__.py`），快照模式跑通：
  - 零证据的 demo 结构 → 全部 `unassessed`，不编造任何数字；
  - 9 事件的合成样本 → 1 条重复、1 条 B 级饿死、1 项过期 120 天，重放可判 3 / 弃权 6；
  - 带 `attempt_no` 的样本 → 同一 attempt 写两次被算一次（`稀疏 … 最多 2`，而不是 3），并单独报出「同一次尝试重复」；
  - 复习队列 → 顺序由 `过期 × (1+依赖) × 难度` 决定，推断项列进「无法排期」。

## 6. 唯一还缺的东西：真实数字

**真实覆盖率/稀疏度/重复率还没有。** 这台机器上没有 `backend/.env`、没有 `.venv`、没有 `sqlalchemy`，所以数据库模式一次都没跑过。审计器本身已验证；缺的是数据，不是代码。

拿到库之后跑：

```bash
cd backend
.venv/Scripts/python.exe scripts/learner_state_audit.py --all
# 或者先锁一个作用域并留证：
.venv/Scripts/python.exe scripts/learner_state_audit.py \
    --space "<空间名>" --user <uuid> --dump-snapshot p0.json
.venv/Scripts/python.exe scripts/learner_state_audit.py --snapshot p0.json --now 2026-12-11T00:00:00+00:00
```

快照 + 固定 `--now` 可以逐字节复现一份报告 —— 这是「测量」与「截图」的区别，也是 P1 拿它做回归的前提。

## 7. 这一步暴露的文档问题

- `backend/models/knowledge.py` 引用 `planning/learner-state-v1-execution-plan.md`，该文件不在工作树里。
- `backend/ai/knowledge/PORTABLE.md` 引用 `EVIDENCE_FLOW.md`，同样不存在（其说法「生产有两个写入口、Free Course 的 observation 只被 count 从未 admit」目前无法核对）。
- 两处都不阻塞 P0，但 P1 之前应补，否则「凭什么是这样」的答案会继续只存在于代码里。

## 8. P0 记分卡（等真实数字）

拿到库后跑一次 `--all`，把这十个数字填进来，然后关掉 P0：

| 数字 | 值 | 来源字段 |
|---|---|---|
| 覆盖率 | | `coverage.coverage` |
| 每项证据数 中位 / p90 | | `coverage.records_p50 / p90` |
| 没有自己记录的项 | | `coverage.records_zero` |
| 有证据但一条没算数 | | `coverage.unassessed_with_evidence` |
| B 级饿死项 | | `evidence.rubric_starved_items` |
| 同一步重复 / 同时刻重复 | | `evidence.duplicate_ref / duplicate_burst` |
| 同一次尝试重复 | | `invariants.attempts_collapsed` |
| 已过 90 天 | | `staleness.stale` |
| 冷启动首答正确率（区间） | | `slices.cold_start` |
| 决策信息量（mastered − fringe） | | `fringe_contrast` |

其余 P0 交付（审计器、KST-3 基线、构念地图）已完成：
构念地图见 `spirit plan/CONSTRUCT-MAP.md`。
3. 只读 inspector 的口径：把逐项表接到界面上，`estimate` 保持 null。
