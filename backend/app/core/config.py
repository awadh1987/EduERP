"""Application Settings & Feature Flags for EduCloud ERP Backend."""
from __future__ import annotations

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    APP_ENV: str = "development"
    ALLOW_DEMO_LOGIN: bool = False
    COOKIE_SECURE: bool | None = None
    CONTROL_DATABASE_URL: str = "postgresql+asyncpg://erp_admin@pgbouncer:6432/erp_control_plane"
    POSTGRES_ADMIN_URL: str = "postgresql+asyncpg://erp_admin@postgres:5432/postgres"
    REDIS_URL: str = "redis://redis:6379/0"
    TENANT_DB_ENCRYPTION_KEY: str = ""
    DB_ENCRYPTION_KEY: str = ""
    PLATFORM_ADMIN_API_KEY: str = ""
    BASE_DOMAIN: str = "erpdomain.com"
    EDGE_MODE: bool = False
    EDGE_TENANT_DB_URL: str | None = None
    ONBOARDING_REQUIRE_OTP: bool = False
    # Optional Platform-Wide SMTP Fallback (used if tenant_smtp_settings is not enabled)
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""
    SMTP_FROM_NAME: str = "EduCloud ERP"
    SMTP_USE_TLS: bool = True
    SMTP_USE_SSL: bool = False
    # Optional Platform-Wide WhatsApp / Webhook Fallback
    WHATSAPP_PROVIDER: str = "NONE"
    WHATSAPP_ENDPOINT_URL: str = ""
    WHATSAPP_API_TOKEN: str = ""
    WHATSAPP_SENDER_ID: str = ""
    NOTIFICATION_WEBHOOK_URL: str = ""
    NOTIFICATION_WEBHOOK_SECRET: str = ""

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
