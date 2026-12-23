"""Shared pytest fixtures: isolated MemoryRTDB, mocked Gemini AI, mocked Meta API, two retailers."""

from __future__ import annotations

import hashlib
import hmac
import json
from types import SimpleNamespace
from typing import Any, Callable, Dict, List

import pytest
from cryptography.fernet import Fernet

from app import create_app
from app.config import AppConfig
from app.extensions import FirebaseAuthAdapter, MemoryRTDBAdapter
from app.services.gemini_service import GeminiAIService


class FakeMetaClient:
    """Mock Meta Graph API client recording outbound calls."""

    def __init__(self) -> None:
        self.sent_messages: List[Dict[str, Any]] = []
        self.fail_next: str = ""

    def send_text(self, platform: str, recipient_id: str, text: str, credentials: Dict[str, Any], messaging_type: str = "RESPONSE"):
        if self.fail_next:
            from app.services.meta_service import MetaAPIError

            err = self.fail_next
            self.fail_next = ""
            raise MetaAPIError(err, status_code=500)
        ext_id = f"wamid.mock_{len(self.sent_messages) + 1}"
        self.sent_messages.append(
            {
                "kind": "text",
                "platform": platform,
                "recipientId": recipient_id,
                "text": text,
                "accountId": credentials.get("accountId"),
                "externalMessageId": ext_id,
            }
        )
        return {"externalMessageId": ext_id}

    def send_image(self, platform: str, recipient_id: str, image_url: str, caption: str, credentials: Dict[str, Any]):
        ext_id = f"wamid.img_{len(self.sent_messages) + 1}"
        self.sent_messages.append(
            {
                "kind": "image",
                "platform": platform,
                "recipientId": recipient_id,
                "imageUrl": image_url,
                "caption": caption,
                "accountId": credentials.get("accountId"),
                "externalMessageId": ext_id,
            }
        )
        return {"externalMessageId": ext_id}

    def build_oauth_url(self, state: str | None = None):
        return f"https://www.facebook.com/v21.0/dialog/oauth?state={state or 's'}", state or "s"


class ScriptedFakeGeminiClient:
    """Mock Google GenAI client executing scripted function calls and final text replies."""

    def __init__(self, handler: Callable[[str, list, Any], Any]) -> None:
        self._handler = handler
        self.calls: List[Dict[str, Any]] = []
        self.models = self

    def generate_content(self, model: str, contents: list, config: Any):
        self.calls.append({"model": model, "contents": contents, "config": config})
        return self._handler(model, contents, config)


def make_text_response(text: str):
    return SimpleNamespace(text=text, function_calls=[], candidates=[])


def make_tool_call_response(name: str, args: Dict[str, Any]):
    from google.genai import types

    call = SimpleNamespace(name=name, args=args)
    content = types.Content(
        role="model",
        parts=[types.Part.from_function_call(name=name, args=args)],
    )
    return SimpleNamespace(text="", function_calls=[call], candidates=[SimpleNamespace(content=content)])


def sign_meta_body(body_bytes: bytes, app_secret: str) -> str:
    digest = hmac.new(app_secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


@pytest.fixture
def fernet_key() -> str:
    return Fernet.generate_key().decode("utf-8")


@pytest.fixture
def app_ctx(fernet_key: str):
    db = MemoryRTDBAdapter()
    meta = FakeMetaClient()
    cfg = AppConfig(
        flask_env="testing",
        secret_key="test-secret-key-not-for-prod",
        app_base_url="http://localhost:5000",
        data_backend="memory",
        allow_dev_auth=True,
        testing=True,
        gemini_api_key="fake-gemini-key-test",
        gemini_model="gemini-2.5-flash",
        meta_app_id="test_app_id",
        meta_app_secret="test_meta_secret",
        meta_verify_token="test_verify_token",
        token_encryption_key=fernet_key,
        cron_secret="test_cron_secret",
        process_webhooks_inline=False,
        rate_limit_requests_per_minute=1000,
        webhook_rate_limit_per_minute=1000,
    )

    state = {"handler": lambda _m, _c, _cfg: make_text_response("Mock reply from Gemini.")}
    fake_gemini = ScriptedFakeGeminiClient(lambda m, c, g: state["handler"](m, c, g))
    ai_service = GeminiAIService(cfg, client_factory=lambda _k: fake_gemini)

    app = create_app(
        config=cfg,
        db_adapter=db,
        auth_adapter=FirebaseAuthAdapter(dev_mode=True),
        storage_bucket=None,
        ai_service=ai_service,
        meta_client=meta,
    )
    client = app.test_client()

    def register_retailer(email: str, store_name: str, password: str = "secret123"):
        resp = client.post(
            "/api/auth/dev/register",
            json={"email": email, "password": password, "businessName": store_name},
        )
        assert resp.status_code == 201, resp.get_json()
        data = resp.get_json()
        return {
            "token": data["token"],
            "retailerId": data["retailerId"],
            "uid": data["uid"],
            "headers": {"Authorization": f"Bearer {data['token']}"},
        }

    def post_webhook(platform: str, payload: Dict[str, Any], secret: str = "test_meta_secret"):
        raw = json.dumps(payload).encode("utf-8")
        sig = sign_meta_body(raw, secret)
        return client.post(
            f"/api/webhooks/{platform}",
            data=raw,
            content_type="application/json",
            headers={"X-Hub-Signature-256": sig},
        )

    return SimpleNamespace(
        app=app,
        client=client,
        db=db,
        meta=meta,
        cfg=cfg,
        ai_service=ai_service,
        gemini=fake_gemini,
        set_gemini_handler=lambda fn: state.__setitem__("handler", fn),
        register_retailer=register_retailer,
        post_webhook=post_webhook,
    )
