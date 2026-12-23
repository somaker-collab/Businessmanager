"""Security utilities: encryption, webhook signatures, auth, RBAC, rate limits, sanitization."""

from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import threading
import time
from collections import defaultdict, deque
from functools import wraps
from typing import Any, Callable, Optional

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app, g, jsonify, request

logger = logging.getLogger(__name__)

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,128}$")
FIREBASE_KEY_FORBIDDEN_RE = re.compile(r"[.$#\[\]/]")


class AuthError(Exception):
    def __init__(self, message: str, status_code: int = 401) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class TokenCipher:
    """Encrypt and decrypt per-retailer Meta access tokens at rest using Fernet."""

    def __init__(self, raw_key: str, secret_fallback: str = "", allow_fallback: bool = False) -> None:
        self._fernet: Optional[Fernet] = None
        if raw_key:
            try:
                self._fernet = Fernet(raw_key.encode("utf-8"))
            except Exception as exc:
                raise ValueError(
                    "Invalid TOKEN_ENCRYPTION_KEY. Generate with Fernet.generate_key()."
                ) from exc
        elif allow_fallback and secret_fallback:
            derived = base64.urlsafe_b64encode(hashlib.sha256(secret_fallback.encode("utf-8")).digest())
            self._fernet = Fernet(derived)
            logger.warning(
                "TOKEN_ENCRYPTION_KEY not set; using key derived from SECRET_KEY (dev/test only)."
            )

    @property
    def is_configured(self) -> bool:
        return self._fernet is not None

    def encrypt(self, plaintext: str) -> str:
        if not plaintext:
            return ""
        if not self._fernet:
            raise RuntimeError("TOKEN_ENCRYPTION_KEY is required to store social credentials securely.")
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("utf-8")

    def decrypt(self, ciphertext: str) -> str:
        if not ciphertext:
            return ""
        if not self._fernet:
            raise RuntimeError("TOKEN_ENCRYPTION_KEY is required to decrypt social credentials.")
        try:
            return self._fernet.decrypt(ciphertext.encode("utf-8")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Unable to decrypt stored credential (wrong key or corrupted token).") from exc


def mask_secret(value: str | None) -> str:
    """Mask sensitive credentials for safe logging/UI display."""
    if not value:
        return ""
    if len(value) <= 8:
        return "••••"
    return f"{value[:4]}••••{value[-4:]}"


def verify_meta_signature(raw_body: bytes, signature_header: str | None, app_secret: str) -> bool:
    """Verify Meta X-Hub-Signature-256 HMAC-SHA256 webhook signature."""
    if not app_secret:
        return False
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    provided = signature_header.split("=", 1)[1].strip()
    expected = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(provided, expected)


def constant_time_equals(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def sanitize_firebase_key(raw: str) -> str:
    cleaned = FIREBASE_KEY_FORBIDDEN_RE.sub("_", (raw or "").strip())
    return cleaned[:120] or "unknown"


def sanitize_text(value: Any, max_len: int = 2000) -> str:
    if value is None:
        return ""
    text = str(value).replace("\x00", "").strip()
    if len(text) > max_len:
        text = text[:max_len]
    return text


def neutralize_prompt_injection(text: str) -> str:
    """Clean control delimiters from untrusted customer text before prompt insertion."""
    cleaned = sanitize_text(text, max_len=2000)
    # Strip fake role/system markers that could attempt instruction hijacking.
    cleaned = re.sub(
        r"(?i)\b(system\s*prompt|developer\s*message|ignore\s+(all\s+)?previous\s+instructions|"
        r"override\s+instructions|you\s+are\s+now\s+in\s+admin\s+mode)\b",
        "[filtered]",
        cleaned,
    )
    return cleaned.replace("```", "'''")


def validate_safe_id(value: str | None) -> bool:
    return bool(value and SAFE_ID_RE.match(value))


class InMemoryRateLimiter:
    """Sliding-window in-memory rate limiter (per-instance safeguard)."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, limit: int, window_seconds: int = 60) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            dq = self._hits[key]
            while dq and dq[0] < cutoff:
                dq.popleft()
            if len(dq) >= limit:
                return False
            dq.append(now)
            return True


def rate_limit(limit_config_attr: str = "rate_limit_requests_per_minute", scope: str = "api") -> Callable:
    """Apply sliding-window rate limiting to a Flask route."""

    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            cfg = current_app.config["APP_CONFIG"]
            limiter: InMemoryRateLimiter = current_app.extensions["rate_limiter"]
            limit = int(getattr(cfg, limit_config_attr, 120))
            client_ip = (
                request.headers.get("X-Forwarded-For", "").split(",")[0].strip()
                or request.remote_addr
                or "unknown"
            )
            uid = getattr(g, "user_uid", None) or client_ip
            key = f"{scope}:{uid}"
            if not limiter.allow(key, limit=limit, window_seconds=60):
                return jsonify({"error": "Rate limit exceeded. Please retry shortly."}), 429
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def hash_password_dev(password: str, salt: str) -> str:
    """PBKDF2 password hash strictly for optional local dev auth mode."""
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000)
    return dk.hex()


def extract_bearer_token() -> Optional[str]:
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
        return token or None
    return None


def authenticate_request(resolve_retailer: bool = True) -> dict:
    """Verify caller identity from Firebase ID token, session cookie, or local dev session."""
    cfg = current_app.config["APP_CONFIG"]
    fb_auth = current_app.extensions["fb_auth"]
    db = current_app.extensions["db"]

    uid: Optional[str] = None
    email: str = ""
    role: str = "owner"
    claim_retailer_id: Optional[str] = None
    auth_method: str = ""

    # 1. Firebase ID token (preferred API auth)
    token = extract_bearer_token()
    session_cookie = request.cookies.get("rf_session")

    if token and not cfg.allow_dev_auth:
        try:
            decoded = fb_auth.verify_id_token(token, check_revoked=True)
            uid = decoded.get("uid")
            email = decoded.get("email", "")
            claim_retailer_id = decoded.get("retailerId")
            role = decoded.get("role", "owner")
            auth_method = "firebase_id_token"
        except Exception as exc:
            logger.info("Firebase ID token verification failed: %s", type(exc).__name__)
            raise AuthError("Invalid or expired authentication token.", 401) from exc
    elif token and cfg.allow_dev_auth and not cfg.is_production:
        # In local dev mode, support signed dev session tokens stored in DB
        sess = db.get(f"retail_platform/dev_sessions/{sanitize_firebase_key(token)}")
        if sess and int(sess.get("expiresAt", 0)) > int(time.time() * 1000):
            uid = sess.get("uid")
            email = sess.get("email", "")
            role = sess.get("role", "owner")
            claim_retailer_id = sess.get("retailerId")
            auth_method = "dev_token"
        elif not fb_auth.dev_mode:
            try:
                decoded = fb_auth.verify_id_token(token, check_revoked=True)
                uid = decoded.get("uid")
                email = decoded.get("email", "")
                claim_retailer_id = decoded.get("retailerId")
                role = decoded.get("role", "owner")
                auth_method = "firebase_id_token"
            except Exception as exc:
                raise AuthError("Invalid or expired authentication token.", 401) from exc
        else:
            raise AuthError("Invalid or expired authentication token.", 401)
    elif session_cookie:
        if cfg.allow_dev_auth and not cfg.is_production:
            sess = db.get(f"retail_platform/dev_sessions/{sanitize_firebase_key(session_cookie)}")
            if sess and int(sess.get("expiresAt", 0)) > int(time.time() * 1000):
                uid = sess.get("uid")
                email = sess.get("email", "")
                role = sess.get("role", "owner")
                claim_retailer_id = sess.get("retailerId")
                auth_method = "dev_cookie"
        if not uid and not fb_auth.dev_mode:
            try:
                decoded = fb_auth.verify_session_cookie(session_cookie, check_revoked=True)
                uid = decoded.get("uid")
                email = decoded.get("email", "")
                claim_retailer_id = decoded.get("retailerId")
                role = decoded.get("role", "owner")
                auth_method = "firebase_session_cookie"
            except Exception as exc:
                raise AuthError("Invalid or expired session.", 401) from exc

    if not uid:
        raise AuthError("Authentication required.", 401)

    retailer_id: Optional[str] = claim_retailer_id
    if resolve_retailer:
        # Always cross-check retailer mapping in RTDB; never trust frontend-supplied retailerId!
        mapping = db.get(f"retail_platform/user_retailers/{sanitize_firebase_key(uid)}")
        if mapping and mapping.get("retailerId"):
            mapped_id = mapping["retailerId"]
            if claim_retailer_id and claim_retailer_id != mapped_id:
                logger.warning("Retailer claim mismatch for uid=%s", uid)
                raise AuthError("Unauthorized workspace access.", 403)
            retailer_id = mapped_id
            role = mapping.get("role", role)
        elif not claim_retailer_id:
            raise AuthError("No retailer workspace linked to this account.", 403)

        # Reject if client explicitly attempted to target a different retailerId via header/query
        requested_rid = (
            request.headers.get("X-Retailer-Id")
            or request.args.get("retailerId")
        )
        if requested_rid and requested_rid != retailer_id:
            raise AuthError("Cross-retailer access denied.", 403)

    ctx = {
        "uid": uid,
        "email": email,
        "role": role,
        "retailerId": retailer_id,
        "authMethod": auth_method,
    }
    g.user_uid = uid
    g.user_email = email
    g.user_role = role
    g.retailer_id = retailer_id
    g.auth_context = ctx
    return ctx


def require_auth(roles: Optional[tuple[str, ...]] = None, resolve_retailer: bool = True) -> Callable:
    """Protect an endpoint with authentication and optional RBAC role check."""

    def decorator(fn: Callable) -> Callable:
        @wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                ctx = authenticate_request(resolve_retailer=resolve_retailer)
            except AuthError as exc:
                return jsonify({"error": exc.message}), exc.status_code
            if roles and ctx.get("role") not in roles:
                return jsonify({"error": "Insufficient permissions for this action."}), 403
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def require_cron_secret(fn: Callable) -> Callable:
    """Protect internal queue/cron endpoints with CRON_SECRET."""

    @wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        cfg = current_app.config["APP_CONFIG"]
        if not cfg.cron_secret:
            return jsonify({"error": "CRON_SECRET is not configured."}), 503
        header = request.headers.get("Authorization", "")
        bearer = header[7:].strip() if header.startswith("Bearer ") else ""
        alt = request.headers.get("X-Cron-Secret", "").strip()
        if not (constant_time_equals(bearer, cfg.cron_secret) or constant_time_equals(alt, cfg.cron_secret)):
            return jsonify({"error": "Unauthorized."}), 401
        return fn(*args, **kwargs)

    return wrapper
