from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str = "postgresql+psycopg://civicpulse:civicpulse@localhost:5432/civicpulse"
    jwt_secret: str = "development-only-change-this-secret-before-deploying"
    jwt_expire_minutes: int = 60
    admin_cookie_secure: bool = False
    mobile_api_token: str = "development-mobile-token-change-before-deploying"
    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    image_storage_dir: Path = Path("uploads")
    max_image_bytes: int = 10 * 1024 * 1024
    admin_initial_email: str = ""
    admin_initial_password: str = ""
    worker_initial_email: str = ""
    worker_initial_password: str = ""
    worker2_initial_email: str = ""
    worker2_initial_password: str = ""
    worker_resolution_radius_m: float = 25
    sync_secret: str = ""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
