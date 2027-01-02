"""Environment-backed configuration for the Mini Chef ingestion engine."""

from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings loaded from environment variables and optional .env file."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm_provider: Literal["ollama", "openai_compatible"] = "ollama"
    llm_base_url: str = "http://localhost:11434"
    llm_model: str = "gemma4:e4b"
    llm_api_key: str = Field(default="", repr=False)
    llm_timeout_seconds: float = Field(default=120.0, gt=0, allow_inf_nan=False)
    api_keys: str = ""
    data_dir: Path = Path("./data")
    mock_extraction: bool = True
    mock_adapter: bool | None = None
    mock_extractor: bool | None = None
    static_dir: str = ""
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    @field_validator("mock_adapter", "mock_extractor", mode="before")
    @classmethod
    def _empty_string_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def use_mock_adapter(self) -> bool:
        return self.mock_extraction if self.mock_adapter is None else self.mock_adapter

    @property
    def use_mock_extractor(self) -> bool:
        return self.mock_extraction if self.mock_extractor is None else self.mock_extractor

    @property
    def db_path(self) -> Path:
        return self.data_dir / "engine.db"

    @property
    def static_dir_path(self) -> Path | None:
        raw = self.static_dir.strip()
        if not raw:
            return None
        return Path(raw).resolve()

    @property
    def api_keys_map(self) -> dict[str, str]:
        """Parse comma-separated `username:key` pairs into `{key: username}`."""
        mapping: dict[str, str] = {}
        for entry in self.api_keys.split(","):
            entry = entry.strip()
            if not entry or ":" not in entry:
                continue
            username, key = entry.split(":", 1)
            username = username.strip()
            key = key.strip()
            if not username or not key:
                continue
            if not key.isascii():
                raise ValueError("Configured API keys must be ASCII.")
            mapping[key] = username
        return mapping

    def validate_startup(self) -> None:
        if not self.api_keys_map:
            raise RuntimeError(
                "API_KEYS must configure at least one 'username:key' entry (see engine/.env.example)."
            )

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
