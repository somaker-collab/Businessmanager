"""Firebase Admin SDK initialization and unified RTDB adapter layer.

Provides:
- ``FirebaseRTDBAdapter`` backed by ``firebase_admin.db`` for production.
- ``MemoryRTDBAdapter`` implementing the identical path/transaction interface
  for isolated automated tests and explicit local ``DATA_BACKEND=memory`` mode.
"""

from __future__ import annotations

import copy
import logging
import secrets
import threading
import time
from typing import Any, Callable, Dict, Optional

from app.config import AppConfig

logger = logging.getLogger(__name__)


def _split_path(path: str) -> list[str]:
    return [segment for segment in (path or "").strip("/").split("/") if segment]


def _resolve_server_placeholders(value: Any) -> Any:
    """Replace Firebase ServerValue.TIMESTAMP dict markers in memory mode."""
    if isinstance(value, dict):
        if value == {".sv": "timestamp"}:
            return int(time.time() * 1000)
        return {k: _resolve_server_placeholders(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve_server_placeholders(v) for v in value]
    return copy.deepcopy(value)


class MemoryRTDBAdapter:
    """Thread-safe in-memory clone of Firebase Realtime Database operations."""

    is_memory = True

    def __init__(self) -> None:
        self._data: Dict[str, Any] = {}
        self._lock = threading.RLock()

    def _get_parent(self, path: str, create: bool = False) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
        parts = _split_path(path)
        if not parts:
            return None, None
        cur: Any = self._data
        for part in parts[:-1]:
            if not isinstance(cur, dict):
                return None, None
            if part not in cur:
                if not create:
                    return None, None
                cur[part] = {}
            cur = cur[part]
        if not isinstance(cur, dict):
            return None, None
        return cur, parts[-1]

    def get(self, path: str) -> Any:
        with self._lock:
            parts = _split_path(path)
            if not parts:
                return copy.deepcopy(self._data)
            cur: Any = self._data
            for part in parts:
                if not isinstance(cur, dict) or part not in cur:
                    return None
                cur = cur[part]
            return copy.deepcopy(cur)

    def set(self, path: str, value: Any) -> None:
        with self._lock:
            resolved = _resolve_server_placeholders(value)
            parts = _split_path(path)
            if not parts:
                self._data = resolved if isinstance(resolved, dict) else {}
                return
            parent, key = self._get_parent(path, create=True)
            assert parent is not None and key is not None
            if resolved is None:
                parent.pop(key, None)
            else:
                parent[key] = resolved

    def update(self, path: str, updates: Dict[str, Any]) -> None:
        with self._lock:
            base_parts = _split_path(path)
            for rel_key, raw_val in updates.items():
                full_parts = base_parts + _split_path(str(rel_key))
                full_path = "/".join(full_parts)
                resolved = _resolve_server_placeholders(raw_val)
                if resolved is None:
                    self.delete(full_path)
                else:
                    self.set(full_path, resolved)

    def push(self, path: str, value: Any) -> str:
        key = f"-{int(time.time() * 1000):013d}{secrets.token_hex(4)}"
        full_path = f"{path.strip('/')}/{key}"
        self.set(full_path, value)
        return key

    def delete(self, path: str) -> None:
        with self._lock:
            parts = _split_path(path)
            if not parts:
                self._data = {}
                return
            parent, key = self._get_parent(path, create=False)
            if parent is not None and key is not None:
                parent.pop(key, None)

    def transaction(self, path: str, update_fn: Callable[[Any], Any]) -> Any:
        with self._lock:
            current = self.get(path)
            new_value = update_fn(current)
            self.set(path, new_value)
            return copy.deepcopy(new_value)

    def server_timestamp(self) -> int:
        return int(time.time() * 1000)

    def close(self) -> None:
        return None


class FirebaseRTDBAdapter:
    """Wrapper around Firebase Admin SDK Realtime Database references."""

    is_memory = False

    def __init__(self, fb_db_module: Any, app: Any) -> None:
        self._db = fb_db_module
        self._app = app

    def _ref(self, path: str) -> Any:
        clean = (path or "").strip("/")
        return self._db.reference(f"/{clean}" if clean else "/", app=self._app)

    def get(self, path: str) -> Any:
        return self._ref(path).get()

    def set(self, path: str, value: Any) -> None:
        self._ref(path).set(value)

    def update(self, path: str, updates: Dict[str, Any]) -> None:
        self._ref(path).update(updates)

    def push(self, path: str, value: Any) -> str:
        ref = self._ref(path).push(value)
        return str(ref.key)

    def delete(self, path: str) -> None:
        self._ref(path).delete()

    def transaction(self, path: str, update_fn: Callable[[Any], Any]) -> Any:
        return self._ref(path).transaction(update_fn)

    def server_timestamp(self) -> Dict[str, str]:
        return {".sv": "timestamp"}

    def close(self) -> None:
        return None


class FirebaseAuthAdapter:
    """Wrapper around Firebase Admin Auth for token verification and claims."""

    def __init__(self, fb_auth_module: Any = None, app: Any = None, dev_mode: bool = False) -> None:
        self._auth = fb_auth_module
        self._app = app
        self.dev_mode = dev_mode

    def verify_id_token(self, token: str, check_revoked: bool = True) -> dict:
        if not self._auth:
            raise RuntimeError("Firebase Auth is not initialized.")
        return self._auth.verify_id_token(token, app=self._app, check_revoked=check_revoked)

    def create_session_cookie(self, id_token: str, expires_in_seconds: int = 86400 * 5) -> str:
        import datetime

        if not self._auth:
            raise RuntimeError("Firebase Auth is not initialized.")
        return self._auth.create_session_cookie(
            id_token,
            expires_in=datetime.timedelta(seconds=expires_in_seconds),
            app=self._app,
        )

    def verify_session_cookie(self, cookie: str, check_revoked: bool = True) -> dict:
        if not self._auth:
            raise RuntimeError("Firebase Auth is not initialized.")
        return self._auth.verify_session_cookie(
            cookie, app=self._app, check_revoked=check_revoked
        )

    def set_custom_user_claims(self, uid: str, claims: dict) -> None:
        if not self._auth:
            return
        self._auth.set_custom_user_claims(uid, claims, app=self._app)

    def get_user(self, uid: str) -> Any:
        if not self._auth:
            return None
        return self._auth.get_user(uid, app=self._app)


def init_backends(config: AppConfig) -> tuple[Any, FirebaseAuthAdapter, Any]:
    """Initialize RTDB, Auth, and Storage bucket based on configuration."""
    if config.data_backend == "memory":
        if config.is_production and not config.testing:
            raise RuntimeError("DATA_BACKEND=memory is forbidden in production.")
        logger.warning("Running with in-memory RTDB adapter (development/test mode only).")
        return MemoryRTDBAdapter(), FirebaseAuthAdapter(dev_mode=True), None

    if not config.has_firebase_admin_creds:
        raise RuntimeError(
            "Firebase Admin credentials are missing. Configure FIREBASE_DATABASE_URL "
            "plus FIREBASE_PROJECT_ID/FIREBASE_CLIENT_EMAIL/FIREBASE_PRIVATE_KEY "
            "(or GOOGLE_APPLICATION_CREDENTIALS), or set DATA_BACKEND=memory for local tests."
        )

    import firebase_admin
    from firebase_admin import auth as fb_auth
    from firebase_admin import credentials, db as fb_db, storage as fb_storage

    app_name = f"retail-platform-{config.firebase_project_id or 'default'}"
    try:
        fb_app = firebase_admin.get_app(app_name)
    except ValueError:
        if config.google_application_credentials:
            cred = credentials.Certificate(config.google_application_credentials)
        else:
            cred = credentials.Certificate(
                {
                    "type": "service_account",
                    "project_id": config.firebase_project_id,
                    "private_key": config.firebase_private_key,
                    "client_email": config.firebase_client_email,
                    "token_uri": "https://oauth2.googleapis.com/token",
                }
            )
        options: Dict[str, Any] = {"databaseURL": config.firebase_database_url}
        if config.firebase_storage_bucket:
            options["storageBucket"] = config.firebase_storage_bucket
        fb_app = firebase_admin.initialize_app(cred, options, name=app_name)

    bucket = None
    if config.firebase_storage_bucket:
        bucket = fb_storage.bucket(config.firebase_storage_bucket, app=fb_app)

    return (
        FirebaseRTDBAdapter(fb_db, fb_app),
        FirebaseAuthAdapter(fb_auth, fb_app, dev_mode=False),
        bucket,
    )
