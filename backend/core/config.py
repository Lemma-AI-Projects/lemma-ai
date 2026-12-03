from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# One model for every use case, the same on both platforms (names as each
# platform's model list gives them, checked 2026-11-30).
_MODELS = ("deepseek-v4.1-flash-1017", "deepseek/deepseek-v4.1-flash-1017")


def _default_chain(timeout_s: int, models: tuple[str, str]) -> list[dict[str, object]]:
    aihubmix_model, openrouter_model = models
    return [
        {
            "platform": "aihubmix",
            "adapter": "openai_compatible",
            "model": aihubmix_model,
            "priority": 0,
            "timeout_s": timeout_s,
        },
        {
            "platform": "openrouter",
            "adapter": "openrouter",
            "model": openrouter_model,
            "priority": 1,
            "timeout_s": timeout_s,
        },
    ]


def _primary_only(timeout_s: int, models: tuple[str, str]) -> list[dict[str, object]]:
    return _default_chain(timeout_s, models)[:1]


# Default routing table: one chain per use case, lower priority wins (a
# backup platform follows the primary where there is one). AI_ROUTES_JSON
# overrides it per use case (a use case it names is replaced whole; the
# others keep these defaults). Schema and validation live in ai/config.py.
#
# Every use case runs on AiHubMix only for now:
# - The ordinary chat and the course chat (课程生成模式) send earlier turns'
#   tool calls back to the model as real tool calls and returns. That kind of
#   history is only sent to a (platform, model) proven to take it — the list
#   is in ai/config.py, checked at startup — and OpenRouter has not been
#   tested with it. They share one model, so a conversation never changes
#   models when its course is confirmed or deleted; 60 s because the timeout
#   also bounds the wait for a streamed chunk while the model thinks.
# - 建课: drawing the map, arranging the syllabus and revising both each
#   produce a long structured answer in one non-streamed call (measured
#   2026-12-01 on deepseek-v4.1-flash-1017: drawing 70-90 s). OpenRouter's
#   structured output fails for them, so a backup attempt would only add
#   waiting before the same failure.
DEFAULT_AI_ROUTES: dict[str, list[dict[str, object]]] = {
    "text_chat": _primary_only(60, _MODELS),
    "course_chat": _primary_only(60, _MODELS),
    "course_map_draw": _primary_only(180, _MODELS),
    "course_syllabus": _primary_only(180, _MODELS),
    "course_revise": _primary_only(180, _MODELS),
}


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
    ai_default_timeout_seconds: float = 30
    # Per-use-case overrides of DEFAULT_AI_ROUTES; empty = defaults only.
    ai_routes_json: str = ""
    # Bind the questionnaire tool in ordinary chat. Off until the frontend
    # renders questionnaire cards; the course chat binds it regardless.
    chat_questionnaire_enabled: bool = False

    redis_url: str = "redis://localhost:6379/0"

    # --- Supabase Storage (core/storage.py) ---
    # Two credentials by design (see core/storage.py): the service-role key
    # signs short-lived download URLs; the S3 access keys authorize boto3
    # multipart uploads/deletes. All default empty so the app boots without
    # storage configured.
    supabase_service_role_key: str = ""
    supabase_s3_endpoint: str = ""
    supabase_s3_region: str = "us-east-1"
    supabase_s3_access_key_id: str = ""
    supabase_s3_secret_access_key: str = ""
    supabase_storage_bucket: str = "lemma-files"
    # boto3 multipart parallelism (parts downloaded concurrently per file).
    storage_download_concurrency: int = 4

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
