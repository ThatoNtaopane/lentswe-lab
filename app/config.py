"""Application configuration loaded from environment variables."""

from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Lentswe Lab"
    jwt_secret_key: str = "dev-local-only-change-in-production-lentswe-lab-2026"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 1440  # 24 hours

    database_url: str = "sqlite:///./lentswe_lab.db"
    master_glossary_dir: str = "./glossaries/master"

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    @property
    def master_glossary_path(self) -> Path:
        path = Path(self.master_glossary_dir)
        path.mkdir(parents=True, exist_ok=True)
        return path


settings = Settings()
