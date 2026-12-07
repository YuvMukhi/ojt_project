from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Workspace Analytics & Document Studio"
    groq_api_key: str = Field(default="")
    groq_model: str = Field(default="openai/gpt-oss-20b")
    groq_lite_model: str = Field(default="openai/gpt-oss-20b")

    storage_root: str = Field(default="./storage")
    max_upload_files: int = 10
    max_upload_size_mb: int = 25
    cors_origins: str = Field(default="http://localhost:3000,http://127.0.0.1:3000")

    @property
    def storage_dir(self) -> Path:
        p = Path(self.storage_root).resolve()
        p.mkdir(parents=True, exist_ok=True)
        return p

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
