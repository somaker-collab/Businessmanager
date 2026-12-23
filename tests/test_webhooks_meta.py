"""Meta social encryption, verification challenges, HMAC signatures, idempotency, and job queue tests."""

from __future__ import annotations

import json

from app.repositories.base import ROOT


def test_webhook_verification_challenges_all_platforms(app_ctx):
    for plat in ("whatsapp", "instagram", "facebook"):
        ok = app_ctx.client.get(
            f"/api/webhooks/{plat}?hub.mode=subscribe&hub.verify_token=test_verify_token&hub.challenge=chal_{plat}"
        )
        assert ok.status_code == 200
        assert ok.get_data(as_text=True) == f"chal_{plat}"

        bad = app_ctx.client.get(
            f"/api/webhooks/{plat}?hub.mode=subscribe&hub.verify_token=wrong&hub.challenge=nope"
        )
        assert bad.status_code == 403


def test_social_tokens_encrypted_and_masked(app_ctx):
    ret = app_ctx.register_retailer("meta@store.com", "Meta Store")
    secret_token = "EAABsbCS1iHgBAsuperSecretMetaAccessToken9999"

    r = app_ctx.client.post(
        "/api/social/accounts/whatsapp/connect",
        headers=ret["headers"],
        json={"accountId": "100200300400", "accountName": "Store WA", "accessToken": secret_token},
    )
    assert r.status_code == 201
    # Response never returns raw token
    assert secret_token not in json.dumps(r.get_json())
    assert "••••" in r.get_json()["account"]["tokenPreview"]

    # Stored DB record holds ciphertext, never plaintext token
    stored = app_ctx.db.get(f"{ROOT}/social_accounts/{ret['retailerId']}/whatsapp")
    assert stored["encryptedAccessToken"] != secret_token
    assert secret_token not in json.dumps(stored)

    # Public status endpoint never exposes token
    status_resp = app_ctx.client.get("/api/social/accounts", headers=ret["headers"])
    assert secret_token not in json.dumps(status_resp.get_json())


def test_invalid_webhook_signature_rejected(app_ctx):
    payload = {"entry": []}
    r = app_ctx.post_webhook("whatsapp", payload, secret="WRONG_SECRET")
    assert r.status_code == 403


def test_whatsapp_instagram_facebook_webhooks_and_idempotency(app_ctx):
    ret = app_ctx.register_retailer("omni@store.com", "Omni Store")
    app_ctx.client.post(
        "/api/social/accounts/whatsapp/connect",
        headers=ret["headers"],
        json={"accountId": "wa_acc_1", "accessToken": "wa_tok_secret_123456"},
    )
    app_ctx.client.post(
        "/api/social/accounts/instagram/connect",
        headers=ret["headers"],
        json={"accountId": "ig_acc_1", "accessToken": "ig_tok_secret_123456"},
    )
    app_ctx.client.post(
        "/api/social/accounts/facebook/connect",
        headers=ret["headers"],
        json={"accountId": "fb_page_1", "accessToken": "fb_tok_secret_123456"},
    )

    wa_payload = {
        "entry": [
            {
                "changes": [
                    {
                        "value": {
                            "metadata": {"phone_number_id": "wa_acc_1"},
                            "contacts": [{"wa_id": "9779801234567", "profile": {"name": "Ram"}}],
                            "messages": [{"id": "wamid.1", "from": "9779801234567", "type": "text", "text": {"body": "Do you have shoes?"}}],
                        }
                    }
                ]
            }
        ]
    }
    ig_payload = {
        "entry": [
            {
                "id": "ig_acc_1",
                "messaging": [
                    {"sender": {"id": "ig_user_1"}, "recipient": {"id": "ig_acc_1"}, "message": {"mid": "ig_mid_1", "text": "Price please?"}}
                ],
            }
        ]
    }
    fb_payload = {
        "entry": [
            {
                "id": "fb_page_1",
                "messaging": [
                    {"sender": {"id": "fb_user_1"}, "recipient": {"id": "fb_page_1"}, "message": {"mid": "fb_mid_1", "text": "Delivery area?"}}
                ],
            }
        ]
    }

    r1 = app_ctx.post_webhook("whatsapp", wa_payload)
    assert r1.status_code == 200 and r1.get_json()["accepted"] == 1
    # Duplicate WhatsApp event is deduplicated
    r1_dup = app_ctx.post_webhook("whatsapp", wa_payload)
    assert r1_dup.status_code == 200 and r1_dup.get_json()["duplicates"] == 1

    r2 = app_ctx.post_webhook("instagram", ig_payload)
    assert r2.status_code == 200 and r2.get_json()["accepted"] == 1

    r3 = app_ctx.post_webhook("facebook", fb_payload)
    assert r3.status_code == 200 and r3.get_json()["accepted"] == 1

    # Unauthorized cron drain rejected
    assert app_ctx.client.post("/api/internal/process-jobs").status_code == 401

    # Authorized queue drain processes all 3 jobs and sends replies on each platform
    drain = app_ctx.client.post(
        "/api/internal/process-jobs", headers={"Authorization": "Bearer test_cron_secret"}
    )
    assert drain.status_code == 200
    assert drain.get_json()["done"] == 3

    platforms_replied = {m["platform"] for m in app_ctx.meta.sent_messages}
    assert platforms_replied == {"whatsapp", "instagram", "facebook"}

    # Re-running drain does not send duplicate replies
    drain2 = app_ctx.client.post(
        "/api/internal/process-jobs", headers={"Authorization": "Bearer test_cron_secret"}
    )
    assert drain2.get_json()["claimed"] == 0
    assert len(app_ctx.meta.sent_messages) == 3
