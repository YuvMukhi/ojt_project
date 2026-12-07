from functools import lru_cache
from typing import List

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "InsightForge API"
    app_env: str = "development"
    auth_disabled: bool = True

    # Database URLs
    database_url: str = Field(
        default="postgresql+psycopg://insightforge:insightforge_dev_password@localhost:5432/insightforge"
    )
    query_ro_database_url: str = Field(
        default="postgresql+psycopg://query_ro:query_ro_dev_password@localhost:5432/insightforge"
    )

    # Better Auth JWT / JWKS verification
    jwks_url: str = Field(default="http://localhost:3000/api/auth/jwks")
    jwt_issuer: str = Field(default="http://localhost:3000")
    jwt_audience: str = Field(default="http://localhost:3000")
    jwks_cache_ttl_seconds: int = 300

    # Security & CORS
    cors_origins: str = Field(default="http://localhost:3000")
    allowed_email_domains: str = Field(default="")

    # LLM Provider: "auto" (prefers Groq if GROQ_API_KEY set, else Gemini), "groq", or "gemini"
    llm_provider: str = Field(default="auto")

    # Groq API (Free Tier — OpenAI-compatible)
    groq_api_key: str = Field(default="")
    groq_model: str = Field(default="openai/gpt-oss-120b")
    groq_lite_model: str = Field(default="openai/gpt-oss-20b")

    # Gemini API (Free Tier)
    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-2.5-flash")
    gemini_lite_model: str = Field(default="gemini-2.5-flash-lite")

    # Storage & upload limits
    storage_root: str = Field(default="./storage")
    max_upload_files: int = 5
    max_upload_size_mb: int = 10
    file_retention_hours: int = 24

    # Rate limits & query guardrails
    chat_rate_limit_per_min: int = 15
    report_rate_limit_per_min: int = 5
    sql_statement_timeout_ms: int = 8000
    sql_max_rows: int = 500

    @property
    def cors_origin_list(self) -> List[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def allowed_domain_list(self) -> List[str]:
        return [d.strip().lower() for d in self.allowed_email_domains.split(",") if d.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
