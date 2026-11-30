from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

_CHAT_MODELS = ("gemini-3.1-flash-lite", "google/gemini-2.5-flash")
# 建课: the same model on both platforms (names as each platform's model list
# gives them, checked 2026-11-30).
_COURSE_MODELS = ("deepseek-v4.1-flash-1017", "deepseek/deepseek-v4.1-flash-1017")


def _default_chain(
    timeout_s: int, models: tuple[str, str], *, effort: str | None = None
) -> list[dict[str, object]]:
    """AiHubMix first, OpenRouter as backup. `effort` asks the model to think
    harder (or less); each platform takes it under its own name
    (ai/model_factory.py reads these from the route's `extra`)."""
    aihubmix_model, openrouter_model = models
    return [
        {
            "platform": "aihubmix",
            "adapter": "openai_compatible",
            "model": aihubmix_model,
            "priority": 0,
            "timeout_s": timeout_s,
            "extra": {"reasoning_effort": effort} if effort else {},
        },
        {
            "platform": "openrouter",
            "adapter": "openrouter",
            "model": openrouter_model,
            "priority": 1,
            "timeout_s": timeout_s,
            "extra": {"reasoning": {"effort": effort}} if effort else {},
        },
    ]


# Default routing table: AiHubMix primary, OpenRouter backup (one fallback chain
# per use case, lower priority wins). AI_ROUTES_JSON overrides it per use case
# (a use case it names is replaced whole; the others keep these defaults).
# Schema and validation live in ai/config.py.
# 建课: the knowledge map (drawing, redrawing edges, ruling the gaps) and the
# syllabus are where a wrong answer costs most, so those four calls ask for
# high thinking effort. They are long structured answers in one non-streamed
# call: measured 2026-11-30 at the default effort, 50-90 s each (ruling about
# 20-60 s), most of it thinking — hence the long timeouts, with room for the
# higher effort. The timeout is per HTTP attempt; the HTTP layer retries once,
# so one request may take up to twice this. AI_CALL_LIMIT_S and LEASE_S in
# services/course_builder/runner.py follow the longest one.
DEFAULT_AI_ROUTES: dict[str, list[dict[str, object]]] = {
    "text_chat": _default_chain(30, _CHAT_MODELS),
    "course_intake": _default_chain(30, _COURSE_MODELS),
    "course_followup": _default_chain(30, _COURSE_MODELS),
    "course_map_draw": _default_chain(240, _COURSE_MODELS, effort="high"),
    "course_map_redraw": _default_chain(240, _COURSE_MODELS, effort="high"),
    "course_map_ruling": _default_chain(120, _COURSE_MODELS, effort="high"),
    "course_syllabus": _default_chain(240, _COURSE_MODELS, effort="high"),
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
