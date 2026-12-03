from functools import lru_cache
from urllib.parse import urlsplit

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Application
    app_name: str = "MeetFlow"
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
    otp_ttl_minutes: int = 10
    otp_max_attempts: int = 5
    login_email_approval: bool = False  # every password login must be approved by clicking a link in an e-mail
    login_approval_ttl_minutes: int = 10
    public_base_url: str = "http://localhost:8001"  # where the e-mailed approval link points (this API, until a front end exists)
    registration_requires_directory_match: bool = True  # only people in the employee directory may register
    auth_rate_limit_per_minute: int = 10
    totp_login_challenge_ttl_seconds: int = 300
    totp_login_challenge_max_attempts: int = 5
    # Rate limiting on every endpoint (Stage 9). Per signed-in user (or per IP when anonymous), per minute, kept in Redis.
    rate_limit_enabled: bool = True
    rate_limit_default_per_minute: int = 300
    rate_limit_heavy_per_minute: int = 30  # processing, search, downloads, exports
    rate_limit_upload_per_minute: int = 20  # audio and voice-sample uploads
    rate_limit_ip_multiplier: int = 5  # backstop per IP = default limit x this, so one address cannot rotate tokens to dodge the limit
    mail_backend: str = "log"  # log (development: writes mail to the log) | gmail | microsoft
    email_max_attempts: int = 6  # per assignment e-mail, with growing delays between attempts
    dispatch_batch_size: int = 50
    reminder_anchor_hour: int = 9  # reminders are anchored to this local hour of the deadline day
    reminder_max_lag_hours: float = 12.0  # a reminder this much later than scheduled is skipped, not sent late
    daily_digest_enabled: bool = True  # organisation-wide switch for the morning employee digest
    daily_digest_send_hour: int = 9  # local organisation time; the scheduler checks every 15 minutes
    daily_digest_max_attempts: int = 3  # failed digest deliveries are retried on later scheduler scans
    chat_webhook_max_attempts: int = 5  # retry budget for Slack/Teams delivery outbox
    chat_webhook_batch_size: int = 50
    task_export_max_attempts: int = 3  # retry budget for Jira/Planner task exports
    task_export_batch_size: int = 20

    # Speech and speaker providers (Stage 3)
    whisper_provider: str = "mock"  # mock | faster_whisper | openai   (mock is refused in production)
    whisper_model: str = "base"  # faster-whisper model size, e.g. base, small, medium, large-v3
    whisper_device: str = "cpu"  # cpu | cuda
    whisper_compute_type: str = "int8"
    whisper_language: str = ""  # empty = auto-detect
    openai_transcription_model: str = "whisper-1"
    diarization_provider: str = "mock"  # mock | none | pyannote  (mock is refused in production)
    pyannote_model: str = "pyannote/speaker-diarization-3.1"
    pyannote_auth_token: str = ""
    speaker_voice_threshold: float = 0.80  # minimum cosine similarity for a voice match
    speaker_voice_margin: float = 0.05  # best match must beat the runner-up by this much

    # Audio handling (Stage 3)
    allowed_audio_extensions: str = "mp3,wav,m4a,mp4,ogg,flac,webm,aac"
    max_audio_hours: float = 6.0
    pipeline_soft_time_limit_minutes: int = 180
    live_max_idle_seconds: int = 120
    live_stale_after_minutes: int = 60

    # Documents (Stage 4)
    mom_template_dir: str = ""  # optional folder of organisation templates (<name>.html.j2, <name>.docx)

    # LLM (Stage 4)
    llm_provider: str = "mock"  # mock | openai (any OpenAI-compatible endpoint)   (mock is refused in production)
    openai_api_key: str = ""
    openai_base_url: str = ""  # e.g. a self-hosted or alternative provider's /v1 URL
    llm_model: str = "gpt-4o"  # an empty value in .env falls back to this
    llm_max_retries: int = 2  # corrective retries when the model returns invalid JSON
    llm_timeout_seconds: float = 120.0
    llm_temperature: float = 0.0  # a negative value means "do not send a temperature"
    llm_analysis_chunk_chars: int = 18000  # approximate prompt window for long-meeting analysis
    llm_analysis_chunk_overlap_segments: int = 2  # retain context across adjacent chunks

    # Email (Stage 5)
    email_provider: str = "gmail"
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""
    microsoft_client_id: str = ""
    microsoft_client_secret: str = ""
    microsoft_tenant_id: str = ""
    microsoft_redirect_uri: str = ""
    # Separate calendar redirects and token records keep Calendar scopes independent from Mail.Send.
    google_calendar_redirect_uri: str = ""
    microsoft_calendar_redirect_uri: str = ""
    token_encryption_key: str = ""
    # Sign in with Google / Microsoft (reuses the client ids and secrets above; each needs its own redirect URI)
    google_login_redirect_uri: str = ""
    microsoft_login_redirect_uri: str = ""
    oauth_login_allowed_domains: str = ""  # comma-separated, e.g. "acme.com"; empty allows any

    # Stage 7
    ack_link_ttl_days: int = 14  # how long the one-click acknowledge link in an assignment e-mail works
    ack_links_enabled: bool = True

    # Stage 8: native meeting rooms (LiveKit). Off until ROOMS_ENABLED=true.
    rooms_enabled: bool = False
    livekit_url: str = "ws://localhost:7880"  # what browsers and apps connect to
    livekit_api_url: str = "http://livekit:7880"  # what this backend calls (inside Docker)
    livekit_api_key: str = "devkey"
    livekit_api_secret: str = "change-me-livekit-secret-change-me-0000"  # development default; set your own, 32+ characters
    room_token_ttl_minutes: int = 180
    room_empty_timeout_seconds: int = 300  # LiveKit closes a room this long after the last person leaves
    room_max_participants: int = 50
    room_invite_ttl_hours: int = 48
    room_auto_process: bool = True  # analyse the meeting automatically once its recordings are collected
    room_recordings_dir: str = "/recordings"  # shared with the egress container
    room_start_muted: bool = False  # a hint to the front end: join with the microphone off
    room_agent_url: str = "ws://localhost:7880"  # how the captions agent reaches LiveKit (it shares the server's network)
    room_chat_max_messages: int = 5000  # per meeting, a guard against spam
    room_max_hours: int = 8  # a room still open after this long is ended automatically
    room_finalize_wait_seconds: int = 240  # how long to wait for recordings to finish after the room closes
    room_recording_notice: str = (
        "This meeting is recorded and analysed to produce minutes and tasks. Speakers are identified automatically from the recording."
    )

    # Storage
    storage_type: str = "local"
    storage_path: str = "./storage"
    max_upload_mb: int = 500
    audio_encryption_key: str = ""  # dedicated persistent key for stored meeting audio and voice samples

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def allowed_audio_extension_set(self) -> set[str]:
        return {e.strip().lower() for e in self.allowed_audio_extensions.split(",") if e.strip()}

    @property
    def broker_url(self) -> str:
        return self.celery_broker_url or self.redis_url

    @property
    def result_backend(self) -> str:
        return self.celery_result_backend or self.redis_url

    @property
    def is_production(self) -> bool:
        return self.app_env.lower() == "production"

    def production_problems(self) -> list[str]:
        """Settings that must not be left at their development values when APP_ENV=production. Empty = fine."""
        problems: list[str] = []
        if len(self.jwt_secret_key) < 32:
            problems.append("JWT_SECRET_KEY must be a random string of at least 32 characters")
        if self.jwt_algorithm not in {"HS256", "HS384", "HS512"}:
            problems.append("JWT_ALGORITHM must be HS256, HS384 or HS512")
        if self.debug:
            problems.append("DEBUG must be false")
        if self.mail_backend.lower() != "log" and not self.token_encryption_key:
            problems.append("TOKEN_ENCRYPTION_KEY is required when MAIL_BACKEND sends real mail")
        if (self.google_calendar_redirect_uri or self.microsoft_calendar_redirect_uri) and not self.token_encryption_key:
            problems.append("TOKEN_ENCRYPTION_KEY is required when calendar OAuth connections are configured")
        if len(self.audio_encryption_key) < 32:
            problems.append("AUDIO_ENCRYPTION_KEY must be a strong persistent value of at least 32 characters")
        # SSO is optional, but when enabled its callback and provider credentials must be production-safe.
        if self.google_login_redirect_uri:
            if not (self.google_client_id and self.google_client_secret):
                problems.append("GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET are required when Google sign-in is enabled")
            if urlsplit(self.google_login_redirect_uri).scheme != "https" or not urlsplit(self.google_login_redirect_uri).netloc:
                problems.append("GOOGLE_LOGIN_REDIRECT_URI must be an absolute HTTPS URL in production")
        if self.microsoft_login_redirect_uri:
            if not (self.microsoft_client_id and self.microsoft_client_secret):
                problems.append("MICROSOFT_CLIENT_ID and MICROSOFT_CLIENT_SECRET are required when Microsoft sign-in is enabled")
            if urlsplit(self.microsoft_login_redirect_uri).scheme != "https" or not urlsplit(self.microsoft_login_redirect_uri).netloc:
                problems.append("MICROSOFT_LOGIN_REDIRECT_URI must be an absolute HTTPS URL in production")
            if self.microsoft_tenant_id.strip().lower() in {"", "common", "organizations", "consumers"}:
                problems.append("MICROSOFT_TENANT_ID must identify your own tenant when Microsoft sign-in is enabled")
        if self.rooms_enabled and (self.livekit_api_secret == "change-me-livekit-secret-change-me-0000" or len(self.livekit_api_secret) < 32):
            problems.append("LIVEKIT_API_SECRET must be your own secret of at least 32 characters when ROOMS_ENABLED=true")
        if not self.rate_limit_enabled:
            problems.append("RATE_LIMIT_ENABLED must be true")
        urls = [self.frontend_base_url, self.public_base_url, *self.cors_origin_list]
        if any(u.startswith("http://") and ("localhost" in u or "127.0.0.1" in u) for u in urls):
            problems.append("FRONTEND_BASE_URL, PUBLIC_BASE_URL and CORS_ORIGINS must be your real https addresses, not localhost")
        return problems


@lru_cache
def get_settings() -> Settings:
    return Settings()
