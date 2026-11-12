from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Application
    app_name: str = "MeetingIntelligence"
    app_env: str = "development"
    debug: bool = False
    secret_key: str = ""
    api_v1_prefix: str = "/api/v1"
    cors_origins: str = "http://localhost:3000"  # comma-separated
    frontend_base_url: str = "http://localhost:3000"
    default_timezone: str = "Asia/Kolkata"
    log_level: str = "INFO"
    log_json: bool = True

    # Infrastructure
    database_url: str = "postgresql+asyncpg://meeting:meeting@localhost:5432/meeting_intelligence"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = ""
    celery_result_backend: str = ""

    # Auth
    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 30
    jwt_refresh_token_expire_days: int = 14
    require_email_verification: bool = True
    registration_requires_directory_match: bool = True  # only people in the employee directory may register
    verification_token_expire_hours: int = 48
    password_reset_expire_minutes: int = 60
    auth_rate_limit_per_minute: int = 10
    mail_backend: str = "log"  # Stage 5 adds gmail / microsoft

    # AI providers (Stage 3/4)
    llm_provider: str = "openai"
    openai_api_key: str = ""
    openai_base_url: str = ""
    llm_model: str = "gpt-4o"
    whisper_model: str = "base"
    pyannote_auth_token: str = ""

    # Email (Stage 5)
    email_provider: str = "gmail"
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""
    microsoft_client_id: str = ""
    microsoft_client_secret: str = ""
    microsoft_tenant_id: str = ""
    token_encryption_key: str = ""

    # Storage
    storage_type: str = "local"
    storage_path: str = "./storage"
    max_upload_mb: int = 500

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def result_backend(self) -> str:
        return self.celery_result_backend or self.redis_url

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
