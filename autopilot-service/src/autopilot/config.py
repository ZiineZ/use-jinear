from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AUTOPILOT_",
        env_file=".env",
        extra="ignore",
    )

    environment: Literal["development", "test", "production"] = "development"
    auth_mode: Literal["development", "jinear_jwt"] = "development"
    database_path: Path = Path(".data/autopilot.db")
    working_copy_path: Path = Path(".data/working-copies")
    working_copy_provider: Literal["local", "onedrive-local-sync"] = "local"
    working_copy_display_path: str = "Local working-copy folder"
    timezone: str = "Europe/Amsterdam"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    frontend_url: str = "http://localhost:5173"
    token_encryption_key: str | None = None

    jinear_jwt_secret: str | None = None
    jinear_core_url: str = "http://jinear-core:8008"
    jinear_bridge_enabled: bool = False

    deepseek_api_key: str | None = None
    deepseek_base_url: str = "https://api.deepseek.com"
    deepseek_model: str = "deepseek-v4-flash"
    deepseek_timeout_seconds: float = 30.0

    google_client_id: str | None = None
    google_client_secret: str | None = None
    google_redirect_uri: str | None = None
    microsoft_client_id: str | None = None
    microsoft_client_secret: str | None = None
    microsoft_tenant: str = "common"
    microsoft_redirect_uri: str | None = None
    microsoft_teams_enabled: bool = False
    automatic_preparation_enabled: bool = True
    automatic_preparation_min_minutes: int = 45

    planning_horizon_days: int = 28
    committed_horizon_hours: int = 48
    freeze_horizon_minutes: int = 90
    daily_capacity_ratio: float = 0.70
    solver_timeout_seconds: float = 8.0
    background_sync_enabled: bool = True
    ingestion_poll_minutes: int = 15


@lru_cache
def get_settings() -> Settings:
    return Settings()
