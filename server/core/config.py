"""Server settings, loaded from env, `.env` and `server/.env`."""
from pathlib import Path
from typing import Optional

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]
FACE_MODELS_DIR = REPO_ROOT / "edge" / "models" / "face"


class Settings(BaseSettings):
    APP_ENV: str = "development"
    PROJECT_NAME: str = "Smart Parcel Locker Server"
    API_V1_STR: str = "/api/v1"
    SECRET_KEY: str = "supersecretkey-smart-parcel-locker-change-in-production"
    DATABASE_URL: str = "sqlite:///./parcel_locker.db"

    TELEGRAM_BOT_TOKEN: Optional[str] = None
    TELEGRAM_DEFAULT_CHAT_ID: Optional[int] = None
    TELEGRAM_BOT_USERNAME: str = "SmartParcelLockerBot"
    ENABLE_TELEGRAM_BOT_POLLING: bool = True

    FACE_DEVICE_KEY: Optional[str] = None
    FACE_YUNET: str = str(FACE_MODELS_DIR / "face_detection_yunet_2023mar.onnx")
    FACE_SFACE: str = str(FACE_MODELS_DIR / "face_recognition_sface_2021dec.onnx")

    OTA_SIGNING_KEY: Optional[str] = None
    OTA_AGENT_KEY: Optional[str] = None

    OTP_VALID_HOURS: int = 72
    OTP_LENGTH: int = 6
    MAX_OTP_ATTEMPTS: int = 3
    LOCKOUT_SECONDS: int = 60
    MIN_FREE_DISTANCE_CM: float = 8.0

    model_config = SettingsConfigDict(
        env_file=(str(REPO_ROOT / ".env"), str(REPO_ROOT / "server" / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    @field_validator(
        "TELEGRAM_BOT_TOKEN",
        "TELEGRAM_DEFAULT_CHAT_ID",
        "FACE_DEVICE_KEY",
        "OTA_SIGNING_KEY",
        "OTA_AGENT_KEY",
        mode="before",
    )
    @classmethod
    def _blank_to_none(cls, value):
        return None if isinstance(value, str) and not value.strip() else value

    @staticmethod
    def resolve_path(raw: str) -> Path:
        path = Path(raw)
        return path if path.is_absolute() else REPO_ROOT / path


settings = Settings()
