"""Application settings, loaded from environment variables (and backend/.env locally).

Every environment variable the backend reads is declared here and documented in
backend/.env.example. Variables for later phases are added in the phase that uses them.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    api_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:3000"

    # Required: no default, so the app refuses to start without it.
    database_url: str = Field(min_length=1)

    # File storage. STORAGE_BACKEND picks the backend for NEW uploads only; existing files are
    # always read and deleted through their own documents.storage_backend.
    storage_backend: Literal["gdrive", "railway"] = "gdrive"
    storage_path: str = "/data/uploads"
    gdrive_client_id: str | None = None
    gdrive_client_secret: str | None = None
    gdrive_refresh_token: str | None = None
    gdrive_folder_id: str | None = None
    max_upload_mb: int = 10

    # Auth (fastapi-users, JWT bearer). Required: the app refuses to start without it.
    jwt_secret: str = Field(min_length=32)
    jwt_lifetime_seconds: int = 86400

    # Guests
    guest_ttl_minutes: int = 15
    guest_max_files: int = 3
    guest_max_questions: int = 20
    guest_cleanup_interval_minutes: int = 10  # APScheduler job; 0 turns the job off (tests)

    # Rate limits (app/core/rate_limit.py, in-memory, one replica). false turns every limit off.
    rate_limit_enabled: bool = True

    # Workspaces
    workspace_max_files: int = 50
    workspace_max_members: int = 100
    user_max_team_workspaces: int = 3
    invite_ttl_hours: int = 168  # 7 days (owner, 2026-12-10)
    frontend_base_url: str = "http://localhost:3000"  # invite links point here

    # Embeddings (Google Gemini API) and chunking. Without GEMINI_API_KEY uploads still work,
    # but documents fail with embedding_unavailable instead of becoming searchable.
    gemini_api_key: str | None = None
    embedding_model: str = "gemini-embedding-2"  # The owner, 2026-12-09 (spec said 001)
    embedding_dim: int = 768  # fixed by migration 0004; changing it means re-embedding everything
    embedding_batch_size: int = 100
    # Free tier allows about 30k tokens a minute, so a batch stays well under that.
    embedding_batch_max_tokens: int = 20000
    embedding_timeout_seconds: float = 30.0
    chunk_size_tokens: int = 800
    chunk_overlap_tokens: int = 100

    # LLM (OpenAI-compatible). Fallback is used on 429/5xx/timeout before the first token.
    llm_primary_provider: str = "groq"
    llm_primary_base_url: str = "https://api.groq.com/openai/v1"
    llm_primary_api_key: str | None = None
    llm_primary_model: str = "openai/gpt-oss-120b"
    llm_fallback_provider: str = "openrouter"
    llm_fallback_base_url: str = "https://openrouter.ai/api/v1"
    llm_fallback_api_key: str | None = None
    llm_fallback_model: str = "google/gemma-4-31b-it:free"
    openrouter_site_url: str | None = None
    openrouter_app_name: str | None = "Nitya Policy Docs"
    llm_temperature: float = 0.1
    llm_max_tokens: int = 2048  # gpt-oss counts its hidden reasoning here too
    llm_timeout_seconds: float = 30.0
    retrieval_top_k: int = 5

    @field_validator("database_url")
    @classmethod
    def use_asyncpg_driver(cls, value: str) -> str:
        """Railway gives postgresql:// (or postgres://); SQLAlchemy async needs +asyncpg."""
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+asyncpg://" + value[len(prefix) :]
        return value

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def gdrive_configured(self) -> bool:
        return all(
            (
                self.gdrive_client_id,
                self.gdrive_client_secret,
                self.gdrive_refresh_token,
                self.gdrive_folder_id,
            )
        )

    @property
    def cors_origin_list(self) -> list[str]:
        return [
            origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
