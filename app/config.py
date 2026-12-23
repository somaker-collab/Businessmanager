"""Centralized application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import List

from dotenv import load_dotenv

load_dotenv()


def _parse_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _parse_int(value: str | None, default: int) -> int:
    if value is None or not value.strip():
        return default
    try:
        return int(value.strip())
    except ValueError:
        return default


def _parse_csv(value: str | None, default: List[str] | None = None) -> List[str]:
    if not value or not value.strip():
        return list(default or [])
    return [item.strip() for item in value.split(",") if item.strip()]


def normalize_private_key(raw: str | None) -> str:
    """Normalize PEM private key newline formatting across hosting providers."""
    if not raw:
        return ""
    key = raw.strip()
    if (key.startswith('"') and key.endswith('"')) or (
        key.startswith("'") and key.endswith("'")
    ):
        key = key[1:-1]
    return key.replace("\\n", "\n")


@dataclass
class AppConfig:
    flask_env: str = "development"
    secret_key: str = "dev-insecure-change-me"
    app_base_url: str = "http://localhost:5000"
    cors_allowed_origins: List[str] = field(default_factory=lambda: ["http://localhost:5000"])

    # Database / auth backend
    data_backend: str = "firebase"  # "firebase" or "memory"
    allow_dev_auth: bool = False
    testing: bool = False

    # Firebase Admin SDK (backend only)
    firebase_database_url: str = ""
    firebase_project_id: str = ""
    firebase_client_email: str = ""
    firebase_private_key: str = ""
    google_application_credentials: str = ""
    firebase_storage_bucket: str = ""

    # Firebase Web client config (public identifiers only)
    firebase_web_api_key: str = ""
    firebase_web_auth_domain: str = ""
    firebase_web_app_id: str = ""
    firebase_web_messaging_sender_id: str = ""

    # Centralized Google Gemini AI (backend only)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    # Official Meta Platforms
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_verify_token: str = ""
    meta_graph_api_version: str = "v21.0"
    meta_oauth_redirect_uri: str = ""

    # Encryption key for per-retailer social tokens
    token_encryption_key: str = ""

    # Webhook processing & background jobs
    cron_secret: str = ""
    process_webhooks_inline: bool = False
    job_batch_size: int = 15
    job_max_attempts: int = 5

    # Rate limits
    rate_limit_requests_per_minute: int = 120
    webhook_rate_limit_per_minute: int = 300

    # Upload constraints
    max_content_length: int = 6 * 1024 * 1024  # 6 MB

    @property
    def is_production(self) -> bool:
        return self.flask_env.lower() in {"production", "prod"}

    @property
    def has_firebase_admin_creds(self) -> bool:
        has_inline = bool(
            self.firebase_project_id
            and self.firebase_client_email
            and self.firebase_private_key
        )
        has_file = bool(
            self.google_application_credentials
            and os.path.exists(self.google_application_credentials)
        )
        return bool(self.firebase_database_url and (has_inline or has_file))

    @classmethod
    def from_env(cls) -> "AppConfig":
        flask_env = os.getenv("FLASK_ENV", "development").strip()
        app_base_url = os.getenv("APP_BASE_URL", "http://localhost:5000").rstrip("/")
        return cls(
            flask_env=flask_env,
            secret_key=os.getenv("SECRET_KEY", "dev-insecure-change-me"),
            app_base_url=app_base_url,
            cors_allowed_origins=_parse_csv(
                os.getenv("CORS_ALLOWED_ORIGINS"),
                [app_base_url],
            ),
            data_backend=os.getenv("DATA_BACKEND", "firebase").strip().lower(),
            allow_dev_auth=_parse_bool(os.getenv("ALLOW_DEV_AUTH"), False),
            firebase_database_url=os.getenv("FIREBASE_DATABASE_URL", "").strip(),
            firebase_project_id=os.getenv("FIREBASE_PROJECT_ID", "").strip(),
            firebase_client_email=os.getenv("FIREBASE_CLIENT_EMAIL", "").strip(),
            firebase_private_key=normalize_private_key(os.getenv("FIREBASE_PRIVATE_KEY")),
            google_application_credentials=os.getenv("GOOGLE_APPLICATION_CREDENTIALS", "").strip(),
            firebase_storage_bucket=os.getenv("FIREBASE_STORAGE_BUCKET", "").strip(),
            firebase_web_api_key=os.getenv("FIREBASE_WEB_API_KEY", "").strip(),
            firebase_web_auth_domain=os.getenv("FIREBASE_WEB_AUTH_DOMAIN", "").strip(),
            firebase_web_app_id=os.getenv("FIREBASE_WEB_APP_ID", "").strip(),
            firebase_web_messaging_sender_id=os.getenv("FIREBASE_WEB_MESSAGING_SENDER_ID", "").strip(),
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash",
            meta_app_id=os.getenv("META_APP_ID", "").strip(),
            meta_app_secret=os.getenv("META_APP_SECRET", "").strip(),
            meta_verify_token=os.getenv("META_VERIFY_TOKEN", "").strip(),
            meta_graph_api_version=os.getenv("META_GRAPH_API_VERSION", "v21.0").strip() or "v21.0",
            meta_oauth_redirect_uri=os.getenv(
                "META_OAUTH_REDIRECT_URI",
                f"{app_base_url}/api/social/oauth/callback",
            ).strip(),
            token_encryption_key=os.getenv("TOKEN_ENCRYPTION_KEY", "").strip(),
            cron_secret=os.getenv("CRON_SECRET", "").strip(),
            process_webhooks_inline=_parse_bool(os.getenv("PROCESS_WEBHOOKS_INLINE"), False),
            job_batch_size=max(1, min(100, _parse_int(os.getenv("JOB_BATCH_SIZE"), 15))),
            job_max_attempts=max(1, min(10, _parse_int(os.getenv("JOB_MAX_ATTEMPTS"), 5))),
            rate_limit_requests_per_minute=max(
                10, _parse_int(os.getenv("RATE_LIMIT_REQUESTS_PER_MINUTE"), 120)
            ),
            webhook_rate_limit_per_minute=max(
                30, _parse_int(os.getenv("WEBHOOK_RATE_LIMIT_PER_MINUTE"), 300)
            ),
        )

    def to_public_config(self) -> dict:
        """Return ONLY safe public configuration for the browser client."""
        firebase_client_enabled = bool(
            self.firebase_web_api_key
            and self.firebase_database_url
            and self.firebase_project_id
        )
        return {
            "appName": "RetailFlow Business Manager",
            "environment": self.flask_env,
            "dataBackend": self.data_backend,
            "allowDevAuth": self.allow_dev_auth and not self.is_production,
            "aiConfigured": bool(self.gemini_api_key),
            "metaOAuthConfigured": bool(self.meta_app_id and self.meta_oauth_redirect_uri),
            "firebase": {
                "enabled": firebase_client_enabled,
                "apiKey": self.firebase_web_api_key if firebase_client_enabled else "",
                "authDomain": self.firebase_web_auth_domain if firebase_client_enabled else "",
                "databaseURL": self.firebase_database_url if firebase_client_enabled else "",
                "projectId": self.firebase_project_id if firebase_client_enabled else "",
                "storageBucket": self.firebase_storage_bucket if firebase_client_enabled else "",
                "appId": self.firebase_web_app_id if firebase_client_enabled else "",
                "messagingSenderId": self.firebase_web_messaging_sender_id
                if firebase_client_enabled
                else "",
            },
        }
