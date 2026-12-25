from fastapi import APIRouter

from api.v1 import (
    board,
    chat,
    companion,
    conversations,
    coordinator,
    courses,
    credits,
    free_courses,
    graphs,
    health,
    knowledge,
    methods,
    notifications,
    pages,
    payments,
    progress,
    projects,
    qbank_admin,
    question_sets,
    scheduled_tasks,
    seria,
    space_goals,
    speech,
    trajectory,
    user_home,
    users,
    webhooks,
)

api_router = APIRouter()
api_router.include_router(health.router)
api_router.include_router(users.router)
# User Home（Global User Layer V0）：跨空间跟着用户走的那一层。
# 只读/写「人」；空间级偏好挂在 /projects/{id}/preferences，两条路由分开。
api_router.include_router(user_home.router)
api_router.include_router(chat.router)
api_router.include_router(conversations.router)
api_router.include_router(projects.router)
api_router.include_router(courses.router)
api_router.include_router(companion.router)
api_router.include_router(graphs.router)
api_router.include_router(progress.router)
# 支付/积分（一次性 credits，PayPal；Stripe 在本分支恒为未就绪）。
api_router.include_router(credits.router)
api_router.include_router(payments.router)
api_router.include_router(webhooks.router)
# 知识层（Learner State）：知识结构 + 纯函数派生的状态 + 唯一的证据写入面。
api_router.include_router(knowledge.router)
# 资料层（Space Context）：空间里放着的资料。写面由 DOC_FULL_API_ENABLED 门控 ——
# 迁移未 apply 之前，它应当回 503（「未启用」）而不是 500（「表不存在」）。
api_router.include_router(pages.router)
# 自由课程（Free Course）：与视频课并行的另一条课程管线（courses.mode='free'）。
api_router.include_router(free_courses.router)
# 语音合成（Speech TTS）：delivery 层的音频源。不在 AI 路由表上（voice-v0 §2.1），
# 复用 AiHubMix 凭据 + base URL，返回二进制音频（不落存储、不签 URL）。
api_router.include_router(speech.router)
# 学习方法（Method V0）：注册表只读；本轮用哪个 Method 由 chat 请求携带并记在会话上。
api_router.include_router(methods.router)
# 通知（Notification V0）：Feed 的通知项。读=列表，写=send()。
api_router.include_router(notifications.router)
# 定时（Scheduler V0）：一个未来事件在指定时间发生；到点调 Notification Sender。
# 任务落在 scheduled_tasks 表，进程内轮询循环负责「到点了吗」。
api_router.include_router(scheduled_tasks.router)
# 协调层（Coordinator V0）：事件驱动的决策层。只读面（决策日志 + 干跑解释）；
# 它由「真正写了证据」的那两处进程内调用，没有外部触发口。
api_router.include_router(coordinator.router)
# 题库（Question Bank）：题组读取 + 开发者构建入口。
api_router.include_router(question_sets.router)
api_router.include_router(qbank_admin.router)
# Mala（神笔马良）：把画板上选中的材料存成一个「投送包」，供下一轮对话引用。
# 它不解析画板（前端 analyzer 是权威），也不调模型 —— 只存住用户选了什么。
api_router.include_router(board.router)
# 空间目标（Goal V0）：这个空间为什么存在。挂在 /projects/{id}/goals 下 ——
# 目标属于空间不属于人，所以它与 /projects/{id}/preferences 同一条路，而
# user_home 那几条路由永远写不到它。
api_router.include_router(space_goals.router)
# 轨迹（Trajectory）：这个空间真实发生过什么。**只读、不调模型** ——
# 图上每一行都对应某张表里的一行；没有依据的位置留白，不补一句话。
api_router.include_router(trajectory.router)
# Seria（P0 纯确定性序列状态机内核）：Space 级动态学习序列与 Chunk 协议，
# 零 LLM 依赖，所有写入走 Patch + 12 条 Zero-Trust 校验 + 乐观锁。
api_router.include_router(seria.router)
