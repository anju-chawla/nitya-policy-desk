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

    storage_backend: Literal["gdrive", "railway"] = "gdrive"

    # Auth (fastapi-users, JWT bearer). Required: the app refuses to start without it.
    jwt_secret: str = Field(min_length=32)
    jwt_lifetime_seconds: int = 86400

    # Guests
    guest_ttl_minutes: int = 15
    guest_max_files: int = 3
    guest_max_questions: int = 20

    # Workspaces
    workspace_max_files: int = 50
    workspace_max_members: int = 100
    user_max_team_workspaces: int = 3

    @field_validator("database_url")
    @classmethod
    def use_asyncpg_driver(cls, value: str) -> str:
        """Railway gives postgresql:// (or postgres://); SQLAlchemy async needs +asyncpg."""
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+asyncpg://" + value[len(prefix) :]
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [
            origin.strip().rstrip("/") for origin in self.cors_origins.split(",") if origin.strip()
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()  # values come from the environment
