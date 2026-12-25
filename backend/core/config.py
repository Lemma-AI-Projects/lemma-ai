from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# Default routing table: AiHubMix primary, OpenRouter backup (one fallback chain
# per use case, lower priority wins). Schema and validation live in ai/config.py.
_DEFAULT_AI_ROUTES_JSON = (
    '{"text_chat": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 30},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 30}'
    '], "course_plan_intro": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 30},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 30}'
    '], "video_qa": ['
    '{"platform": "aihubmix", "adapter": "gemini_video",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 90}'
    '], "video_summary": ['
    '{"platform": "aihubmix", "adapter": "gemini_video",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 90}'
    '], "video_locate": ['
    '{"platform": "aihubmix", "adapter": "gemini_video",'
    ' "model": "gemini-2.5-pro", "priority": 0, "timeout_s": 90}'
    '], "course_intake": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 60},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 60}'
    '], "topic_search": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 60},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 60}'
    '], "course_compose": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 90},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 90}'
    # 视频伴学 (AI 伴学): native gemini_video channel; media_resolution=medium
    # (决策⑨ clarity/cost balance) + thinking on. Single route — video Q&A has
    # no OpenRouter fallback (the file reference is Gemini Files API specific).
    '], "course_companion": ['
    '{"platform": "aihubmix", "adapter": "gemini_video",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 90,'
    ' "extra": {"media_resolution": "medium", "include_thoughts": true}}'
    # Free Course: one route per pipeline step. The course is written by a chain
    # of small structured calls (intent -> map -> gap -> blueprint -> lesson),
    # each with its own prompt and output shape; feedback and the two teaching
    # session calls are learner-facing, hence the shorter timeouts on the turn.
    # Channels stay inside this branch's tested set (aihubmix -> openrouter):
    # main-v2 fell back to deepseek, which is not a channel this branch allows.
'], "free_course_intake": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 60},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 60}'
'], "free_course_map": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 90},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 90}'
'], "free_course_gap": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 60},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 60}'
'], "free_course_blueprint": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 60},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 60}'
'], "free_course_lesson": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 120},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 120}'
'], "free_course_feedback": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 60},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 60}'
'], "free_course_session": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 90},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 90}'
'], "free_course_session_turn": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 60},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 60}'
'], "seria_init": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 60},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 60}'
'], "seria_expand": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 60},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 60}'
'], "seria_detour": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 30},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 30}'
'], "seria_replan": ['
    '{"platform": "aihubmix", "adapter": "openai_compatible",'
    ' "model": "gemini-2.5-flash", "priority": 0, "timeout_s": 60},'
    ' {"platform": "openrouter", "adapter": "openrouter",'
    ' "model": "google/gemini-2.5-flash", "priority": 1, "timeout_s": 60}'
    "]}"
)

# Default video-search routing table: self-built, FREE providers only (no Apify,
# no APIFY token needed). youtube -> yt-dlp ytsearch, bilibili -> official Web
# search. Lower priority wins; add an apify_* route at a higher priority number
# to opt into a paid fallback (see backend/.env.example). Schema + startup
# validation live in ai/search/config.py. Per-provider knobs go in `extra`
# (full_extract for yt-dlp, wbi signing for bilibili — both off by default).
_DEFAULT_SEARCH_ROUTES_JSON = (
    '{"youtube": [{"provider": "ytdlp_youtube", "max_items": 20,'
    ' "timeout_s": 60, "priority": 0, "extra": {"full_extract": false}}],'
    ' "bilibili": [{"provider": "bili_search", "max_items": 20,'
    ' "timeout_s": 30, "priority": 0, "extra": {"wbi": false}}]}'
)

# Default worker-side video-download routing. YouTube remains yt-dlp. Bilibili
# prefers BBDown TV API and keeps yt-dlp (with Bili headers) as the 480P fallback.
_DEFAULT_VIDEO_DOWNLOAD_ROUTES_JSON = (
    '{"youtube": ["ytdlp"],'
    ' "bilibili": ["bbdown", "ytdlp-fallback"],'
    ' "default": ["ytdlp"]}'
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:5173"

    supabase_url: str
    supabase_jwt_audience: str = "authenticated"
    supabase_jwt_secret: str = ""

    database_url: str

    openrouter_api_key: str
    aihubmix_api_key: str
    aihubmix_openai_base_url: str = "https://aihubmix.com/v1"
    aihubmix_gemini_base_url: str = "https://aihubmix.com/gemini"
    ai_default_timeout_seconds: float = 30
    # native | pydantic_ai — stays native until probes 3-6 all pass (终稿 8.2).
    ai_video_engine: str = "native"
    ai_routes_json: str = _DEFAULT_AI_ROUTES_JSON

    # --- Speech (TTS) ---
    # Delivery-layer audio (Free Course voice + board). Reuses the AiHubMix
    # credential + base URL above — zero new secrets — and is deliberately NOT on
    # the AI routing table (plan §2.1). Billed per input character, not per token.
    # Model must be one of AiHubMix's TTS models (tts-1 / tts-1-hd /
    # gpt-4o-mini-tts); voice is an OpenAI voice name (alloy, nova, shimmer, ...).
    speech_tts_model: str = "gpt-4o-mini-tts"
    speech_tts_voice: str = "alloy"
    speech_tts_timeout_seconds: float = 30

    redis_url: str = "redis://localhost:6379/0"
    # Netscape-format cookie file for yt-dlp. B站 risk control (HTTP 412)
    # can still affect the yt-dlp fallback path. Primary anonymous B站 chapter
    # downloads use BBDown TV API instead.
    ytdlp_cookie_file: str | None = None
    ytdlp_socket_timeout_seconds: int = 30

    # --- Worker video download backends ---
    # URL -> local mp4 routing for Celery tasks. Schema is intentionally simple:
    # platform -> ordered backend names. Parsing/execution lives in tasks/.
    video_download_routes_json: str = _DEFAULT_VIDEO_DOWNLOAD_ROUTES_JSON
    video_download_timeout_seconds: int = 1800
    ffmpeg_path: str = "ffmpeg"
    bbdown_binary_path: str = ""
    bbdown_use_tv_api: bool = True
    bbdown_quality_priority: str = "720P 高清,480P 清晰"
    bbdown_encoding_priority: str = "avc,hevc,av1"
    # Reserved for a future logged-in 1080P path. Keep empty for anonymous mode.
    bbdown_cookie: str = ""

    # --- Video search (Apify) ---
    # Default empty so the app boots and the offline smoke runs without a key;
    # video search isn't on the web request path. Real value goes in backend/.env.
    apify_api_token: str = ""
    search_routes_json: str = _DEFAULT_SEARCH_ROUTES_JSON

    # --- Course video assets (Supabase Storage) ---
    # Two credentials by design (see core/storage.py): the service-role key
    # signs short-lived playback URLs; the S3 access keys authorize boto3
    # multipart uploads/deletes. All default empty so the app/smoke boot without
    # storage configured — only the video pipeline needs them.
    supabase_service_role_key: str = ""
    supabase_s3_endpoint: str = ""
    supabase_s3_region: str = "us-east-1"
    supabase_s3_access_key_id: str = ""
    supabase_s3_secret_access_key: str = ""
    supabase_storage_bucket: str = "course-videos"
    # 学习空间资料文件（PDF / 图片）的落盘目录。空 = `backend/var/materials`
    # （本地开发默认值，gitignored）。这是 `material_storage` 的**本地**实现：
    # 将来换成对象存储时，换的是那个模块，不是这一行，也不动 `pages.storage_key`。
    material_storage_dir: str = ""
    # Sliding expiry: assets untouched this long are swept (lazy re-download on
    # next access). Signed URLs are short-lived and re-minted on every fetch.
    video_asset_ttl_days: int = 30
    # 6h: must comfortably exceed a full lecture so playback never outlives its
    # URL mid-watch; the client re-fetches to re-mint anyway.
    video_signed_url_ttl_seconds: int = 21600
    # boto3 multipart parallelism (parts uploaded concurrently per file).
    video_download_concurrency: int = 4

    # --- Doc layer / Data Layer (pages + blocks = Space Context) ---
    # The tables are created by migration d5e6f7a8b9c0, which is written but
    # NOT applied yet. Defaults False on purpose: with the flag off the
    # /api/v1/pages surface answers 503 ("disabled"), which a client can tell
    # apart from a 500 ("broken" — a missing table). Flip it to True in .env
    # once the migration has run.
    doc_full_api_enabled: bool = False

    # --- Scheduler (a future event happening at its time) ---
    # The clock is an in-process poll loop started by the app's lifespan: it asks
    # "is anything due?" every `scheduler_poll_seconds`. The tasks themselves are
    # rows in `scheduled_tasks`, so the loop owns no state and a restart recovers
    # whatever came due meanwhile. Off only for tests / one-off scripts that must
    # not fire anything behind their back.
    scheduler_enabled: bool = True
    # Five seconds is the resolution of "the time has come" in V0: short enough
    # that a "30 seconds from now" demo fires while the learner is still looking
    # at the page, long enough to be one indexed SELECT every five seconds.
    scheduler_poll_seconds: float = 5.0

    # --- Seria P3 offline replan sweep ---
    # Runs as an independent async poll loop in main.py lifespan (sibling to
    # scheduler-clock, never coupling into scheduler_service.py).
    seria_offline_replan_enabled: bool = True
    seria_offline_replan_poll_seconds: float = 900.0
    seria_offline_replan_batch_size: int = 20

    # --- PayPal payments (credits, one-time purchase) ---
    # Mode: "sandbox" (dev, no real money) | "live" (prod). Stays "sandbox"
    # until the sandbox loop is verified end to end.
    paypal_mode: str = "sandbox"
    paypal_sandbox_client_id: str = ""
    paypal_sandbox_client_secret: str = ""
    paypal_live_client_id: str = ""
    paypal_live_client_secret: str = ""
    # Webhook ID from the PayPal app's webhook config (used to verify event
    # signatures). Empty in dev: the endpoint then skips verification.
    paypal_webhook_id: str = ""

    # --- PayPal helpers (derived from the fields above) ---

    @property
    def paypal_is_live(self) -> bool:
        return self.paypal_mode == "live"

    @property
    def paypal_client_id(self) -> str:
        return (
            self.paypal_live_client_id
            if self.paypal_is_live
            else self.paypal_sandbox_client_id
        )

    @property
    def paypal_client_secret(self) -> str:
        return (
            self.paypal_live_client_secret
            if self.paypal_is_live
            else self.paypal_sandbox_client_secret
        )

    @property
    def paypal_api_base(self) -> str:
        return (
            "https://api.paypal.com"
            if self.paypal_is_live
            else "https://api.sandbox.paypal.com"
        )

    @property
    def paypal_ready(self) -> bool:
        """True when the active mode's client id + secret are both present."""
        return bool(self.paypal_client_id and self.paypal_client_secret)

    @property
    def stripe_ready(self) -> bool:
        """Stripe is not wired up on this branch — always False, so the frontend
        keeps the card button disabled and only PayPal goes live."""
        return False

    # --- Question bank (学科网 XOP) ---
    # Credentials default empty so the app boots without an account; the http
    # provider refuses to run until they are set.
    xkw_app_id: str = ""
    xkw_secret: str = ""
    xkw_base_url: str = "https://openapi.xkw.com"
    # 1 = documented sha1 scheme (Xop-Sign); 2 = hmac-sha256 (Xop-Sign-V2),
    # only present in the official Java client — verify with a real account.
    xkw_sign_version: int = 1
    xkw_timeout_seconds: float = 15
    # fixture | http. fixture serves the doc samples offline and never bills.
    qbank_xkw_provider: str = "fixture"
    # Master switch for building question sets (every build may cost money).
    qbank_xkw_enabled: bool = True
    qbank_max_calls_per_set: int = 2
    qbank_global_daily_call_cap: int = 200
    # Comma-separated profile UUIDs allowed to use the developer entry points.
    qbank_admin_user_ids: str = ""
    # Salt for the client_user_id sent to XKW (never the raw user UUID).
    qbank_client_user_salt: str = ""

    @property
    def qbank_admin_user_id_set(self) -> frozenset[str]:
        return frozenset(
            part.strip().lower()
            for part in self.qbank_admin_user_ids.split(",")
            if part.strip()
        )

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def supabase_jwt_issuer(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1"

    @property
    def supabase_jwks_url(self) -> str:
        return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
