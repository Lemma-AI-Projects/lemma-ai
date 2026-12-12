# 本地可验证环境

这台机器原本缺三样东西：`backend/.env`、Python 依赖、一个能连的数据库。缺任何一样，Learner State 的库侧代码就永远停在「只做过编译检查」。这份记录说明现在有什么、怎么用、以及它**不能**证明什么。

## 1. 现在有什么

| 东西 | 位置 | 说明 |
|---|---|---|
| 依赖环境 | `backend/.venv` | 被 `backend/.gitignore:9` 忽略。Python 3.13.12，SQLAlchemy 2.1.10、asyncpg、pydantic、alembic、pytest、pytest-asyncio、fastapi、pyjwt、celery[redis]、pydantic-ai-slim、google-genai、boto3、supabase、lxml、apify-client、yt-dlp |
| 数据库 | `C:\Users\zhangph\.lemma-pg`（端口 55432） | PostgreSQL 16.4 官方 Windows 二进制，一次性 `initdb` 到 `data/`，库名 `lemma_test` |
| 配置 | `backend/.env` | 被 `backend/.gitignore:12` 忽略。AI key 全是占位符 —— Learner State 全链路不调用模型 |
| 测试夹具依赖 | 迁移只需要 `auth.users` | 整条迁移链只引用 Supabase 的 `auth.users`（三处外键），所以本地建一个桩表就够了；没有 RLS 策略进迁移 |

## 2. 怎么用

```bash
# 起库（如果 55432 没在听）
~/.lemma-pg/pgsql/bin/pg_ctl.exe -D ~/.lemma-pg/data \
    -o "-p 55432 -c listen_addresses=127.0.0.1" -l ~/.lemma-pg/pg.log start

# 首次才需要：建库 + Supabase 桩
psql -h 127.0.0.1 -p 55432 -U postgres -d postgres -c "create database lemma_test"
psql -h 127.0.0.1 -p 55432 -U postgres -d lemma_test \
     -c "create schema auth; create table auth.users (id uuid primary key, email varchar);"

cd backend
./.venv/Scripts/python.exe -m alembic upgrade head          # 20 条迁移，含合并的两个头
./.venv/Scripts/python.exe -m pytest -q                     # 601 passed
./.venv/Scripts/python.exe scripts/check_knowledge_core.py  # 101 passed，无库也能跑
```

只读的三个入口（需要库）：

```bash
./.venv/Scripts/python.exe scripts/learner_state_audit.py --all
./.venv/Scripts/python.exe scripts/learner_state_audit.py --space "<空间名>" --user <uuid> --dump-snapshot p0.json
./.venv/Scripts/python.exe scripts/learner_state_review.py  --space "<空间名>" --user <uuid>
```

## 3. 这套环境抓到了什么

不是「跑通就算」，有三个真实缺陷是被它逼出来的：

1. **`to_records` 丢了特征行。** 审计自己重算出的 `duplicate_attempts` 是 0，而 `compute_state` 是 1 —— 一个假的「0 条重复」会让 P0 的重复率看起来合格。已修，并有回归测试（`tests/services/test_knowledge_audit_service.py`）。
2. **陈旧度出现 `-0 天`。** 库里 `now()` 比注入的 `now` 晚几十毫秒，负数进了中位数。现在负年龄夹到 0，并注明那是时钟差而不是「未来」。
3. **两个迁移头。** `alembic upgrade head` 在这条分支上本来会直接报 multiple heads。新迁移 `b8e1c4a90f21` 的 `down_revision` 写成二元组，把链合回单头 —— 这是本地跑迁移才能发现的事。

## 4. 它还证明了什么

- 20 条迁移在干净库上依次通过，外键、CHECK、索引都真实建立。
- `knowledge_evidence_features` 的读写：`attempt_no=1` 写两次 → 两条证据行、一条特征行组、`compute_state` 折叠成一条并报 `duplicate_attempts=1`。
- 两个新接口在真实 HTTP 上通过（`tests/api/test_knowledge_state_api.py`）：队列顺序 `66.0 / 20.0`、`dueTotal`、inspector 的 `counted` / `uncounted` 分离、越界 item 的 404 `item_not_in_space`。
- 审计 → 快照 → 离线重放这条链路：`--dump-snapshot` 写出的 JSON 能被 `--snapshot` 读回并给出同样的十个数字。

## 5. 它不能证明什么

- **不是生产数据。** 上面的数字来自夹具学习者，覆盖率 60%、重复 1 条这类值只说明管线在工作，不是产品的真实状况。P0 记分卡仍然要用真库填。
- **不是 Supabase。** 本地 PG 16.4 与 Supabase 的版本、连接池（pooler）、RLS 都不同。判分逻辑与 SQL 形状可信，权限行为不可信。
- **SQLAlchemy 是 2.1.10**，项目 `pyproject.toml` 写的是 `>=2.0.50`；两者在这条路径上没有差异，但生产用的具体版本以 `uv.lock` 为准。
- **`.env` 是占位符。** AI key 从未被解引用（Learner State 不调模型），但任何需要模型的功能在这个环境里都会失败。
- **数据库进程是本会话拉起的**，不注册为 Windows 服务。重启机器后要按 §2 第一条命令重新启动。
