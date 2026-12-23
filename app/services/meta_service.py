"""Official Meta Graph API client (WhatsApp Cloud, Instagram Messaging, Facebook Messenger)."""

from __future__ import annotations

import logging
import secrets
from typing import Any, Dict, Optional
from urllib.parse import urlencode

import requests

from app.config import AppConfig

logger = logging.getLogger(__name__)

META_OAUTH_SCOPES = [
    "whatsapp_business_management",
    "whatsapp_business_messaging",
    "pages_show_list",
    "pages_messaging",
    "pages_manage_metadata",
    "instagram_basic",
    "instagram_manage_messages",
]


class MetaAPIError(Exception):
    def __init__(self, message: str, status_code: int = 502, code: Optional[int] = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


class MetaClient:
    """Thin wrapper over official Meta Graph API endpoints."""

    def __init__(self, config: AppConfig, session: Optional[requests.Session] = None) -> None:
        self._config = config
        self._http = session or requests.Session()

    @property
    def base_url(self) -> str:
        ver = self._config.meta_graph_api_version or "v21.0"
        return f"https://graph.facebook.com/{ver}"

    def _post_json(self, url: str, token: str, payload: Dict[str, Any], use_query_token: bool = False) -> Dict[str, Any]:
        headers = {"Content-Type": "application/json"}
        params = {}
        if use_query_token:
            params["access_token"] = token
        else:
            headers["Authorization"] = f"Bearer {token}"
        try:
            resp = self._http.post(url, headers=headers, params=params, json=payload, timeout=15)
        except requests.RequestException as exc:
            raise MetaAPIError(f"Meta API network error: {exc}", status_code=503) from exc

        try:
            body = resp.json()
        except ValueError:
            body = {"raw": resp.text[:300]}

        if resp.status_code >= 400:
            err_obj = body.get("error") if isinstance(body, dict) else {}
            err_msg = (err_obj or {}).get("message") or f"Meta API HTTP {resp.status_code}"
            err_code = (err_obj or {}).get("code")
            raise MetaAPIError(err_msg, status_code=resp.status_code, code=err_code)
        return body

    def send_text(
        self,
        platform: str,
        recipient_id: str,
        text: str,
        credentials: Dict[str, Any],
        messaging_type: str = "RESPONSE",
    ) -> Dict[str, Any]:
        token = credentials.get("accessToken", "")
        account_id = credentials.get("accountId", "")
        if not token or not account_id:
            raise MetaAPIError(f"Missing {platform} access token or account ID.", status_code=400)

        if platform == "whatsapp":
            url = f"{self.base_url}/{account_id}/messages"
            payload = {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": recipient_id,
                "type": "text",
                "text": {"preview_url": False, "body": text[:4096]},
            }
            data = self._post_json(url, token, payload)
            msgs = data.get("messages") or []
            ext_id = msgs[0].get("id", "") if msgs else ""
            return {"externalMessageId": ext_id, "raw": data}

        if platform in ("instagram", "facebook"):
            url = f"{self.base_url}/{account_id}/messages"
            payload: Dict[str, Any] = {
                "recipient": {"id": recipient_id},
                "message": {"text": text[:2000]},
            }
            if platform == "facebook":
                payload["messaging_type"] = messaging_type
            data = self._post_json(url, token, payload, use_query_token=True)
            ext_id = data.get("message_id", "")
            return {"externalMessageId": ext_id, "raw": data}

        raise MetaAPIError(f"Unsupported platform: {platform}", status_code=400)

    def send_image(
        self,
        platform: str,
        recipient_id: str,
        image_url: str,
        caption: str,
        credentials: Dict[str, Any],
    ) -> Dict[str, Any]:
        token = credentials.get("accessToken", "")
        account_id = credentials.get("accountId", "")
        if not token or not account_id:
            raise MetaAPIError(f"Missing {platform} access token or account ID.", status_code=400)

        if platform == "whatsapp":
            url = f"{self.base_url}/{account_id}/messages"
            payload = {
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": recipient_id,
                "type": "image",
                "image": {"link": image_url, "caption": (caption or "")[:1024]},
            }
            data = self._post_json(url, token, payload)
            msgs = data.get("messages") or []
            return {"externalMessageId": msgs[0].get("id", "") if msgs else "", "raw": data}

        if platform in ("instagram", "facebook"):
            url = f"{self.base_url}/{account_id}/messages"
            payload = {
                "recipient": {"id": recipient_id},
                "message": {
                    "attachment": {
                        "type": "image",
                        "payload": {"url": image_url, "is_reusable": True},
                    }
                },
            }
            data = self._post_json(url, token, payload, use_query_token=True)
            return {"externalMessageId": data.get("message_id", ""), "raw": data}

        raise MetaAPIError(f"Unsupported platform: {platform}", status_code=400)

    def send_whatsapp_template(
        self,
        recipient_id: str,
        template_name: str,
        language_code: str,
        body_parameters: list[str],
        credentials: Dict[str, Any],
    ) -> Dict[str, Any]:
        token = credentials.get("accessToken", "")
        account_id = credentials.get("accountId", "")
        url = f"{self.base_url}/{account_id}/messages"
        payload = {
            "messaging_product": "whatsapp",
            "to": recipient_id,
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language_code or "en_US"},
                "components": [
                    {
                        "type": "body",
                        "parameters": [{"type": "text", "text": str(p)[:200]} for p in body_parameters],
                    }
                ],
            },
        }
        data = self._post_json(url, token, payload)
        msgs = data.get("messages") or []
        return {"externalMessageId": msgs[0].get("id", "") if msgs else "", "raw": data}

    # --- Official Meta OAuth helpers ---

    def build_oauth_url(self, state: Optional[str] = None) -> tuple[str, str]:
        if not self._config.meta_app_id:
            raise MetaAPIError("META_APP_ID is not configured on the backend.", status_code=400)
        oauth_state = state or secrets.token_urlsafe(24)
        ver = self._config.meta_graph_api_version or "v21.0"
        params = {
            "client_id": self._config.meta_app_id,
            "redirect_uri": self._config.meta_oauth_redirect_uri,
            "scope": ",".join(META_OAUTH_SCOPES),
            "response_type": "code",
            "state": oauth_state,
        }
        return f"https://www.facebook.com/{ver}/dialog/oauth?{urlencode(params)}", oauth_state

    def exchange_code_for_token(self, code: str) -> Dict[str, Any]:
        if not self._config.meta_app_id or not self._config.meta_app_secret:
            raise MetaAPIError("META_APP_ID and META_APP_SECRET are required for OAuth.", status_code=400)
        url = f"{self.base_url}/oauth/access_token"
        resp = self._http.get(
            url,
            params={
                "client_id": self._config.meta_app_id,
                "client_secret": self._config.meta_app_secret,
                "redirect_uri": self._config.meta_oauth_redirect_uri,
                "code": code,
            },
            timeout=15,
        )
        data = resp.json()
        if resp.status_code >= 400 or "access_token" not in data:
            err = (data.get("error") or {}).get("message", "OAuth token exchange failed.")
            raise MetaAPIError(err, status_code=400)
        return data

    def fetch_connected_pages(self, user_access_token: str) -> list[Dict[str, Any]]:
        url = f"{self.base_url}/me/accounts"
        resp = self._http.get(
            url,
            params={
                "access_token": user_access_token,
                "fields": "id,name,access_token,instagram_business_account{id,username}",
            },
            timeout=15,
        )
        data = resp.json()
        if resp.status_code >= 400:
            err = (data.get("error") or {}).get("message", "Failed to load Meta Pages.")
            raise MetaAPIError(err, status_code=400)
        return data.get("data") or []
