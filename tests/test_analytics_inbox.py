"""Real-data analytics, unified inbox takeover, and customer management tests."""

from __future__ import annotations

from tests.conftest import make_text_response


def test_human_takeover_pauses_ai_until_reenabled(app_ctx):
    ret = app_ctx.register_retailer("inbox@store.com", "Inbox Shop")
    app_ctx.client.post(
        "/api/social/accounts/whatsapp/connect",
        headers=ret["headers"],
        json={"accountId": "wa_in_1", "accessToken": "tok_in_secret_123"},
    )
    app_ctx.set_gemini_handler(lambda _m, _c, _g: make_text_response("AI reply"))

    # First message triggers AI reply
    app_ctx.post_webhook(
        "whatsapp",
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {"phone_number_id": "wa_in_1"},
                                "contacts": [{"wa_id": "9779812345678", "profile": {"name": "Gita"}}],
                                "messages": [{"id": "m1", "from": "9779812345678", "type": "text", "text": {"body": "Hi"}}],
                            }
                        }
                    ]
                }
            ]
        },
    )
    app_ctx.client.post("/api/internal/process-jobs", headers={"Authorization": "Bearer test_cron_secret"})
    assert len(app_ctx.meta.sent_messages) == 1

    # Retailer takes over conversation
    convs = app_ctx.client.get("/api/conversations", headers=ret["headers"]).get_json()["conversations"]
    cid = convs[0]["id"]
    take = app_ctx.client.post(f"/api/conversations/{cid}/takeover", headers=ret["headers"], json={"takeover": True})
    assert take.status_code == 200
    assert take.get_json()["conversation"]["aiEnabled"] is False

    # Second inbound message must NOT trigger AI while human takeover is active
    app_ctx.post_webhook(
        "whatsapp",
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {"phone_number_id": "wa_in_1"},
                                "contacts": [{"wa_id": "9779812345678", "profile": {"name": "Gita"}}],
                                "messages": [{"id": "m2", "from": "9779812345678", "type": "text", "text": {"body": "Are you there?"}}],
                            }
                        }
                    ]
                }
            ]
        },
    )
    app_ctx.client.post("/api/internal/process-jobs", headers={"Authorization": "Bearer test_cron_secret"})
    assert len(app_ctx.meta.sent_messages) == 1  # unchanged!

    # Retailer sends manual reply
    man = app_ctx.client.post(
        f"/api/conversations/{cid}/messages",
        headers=ret["headers"],
        json={"text": "Yes Gita, how can I help?"},
    )
    assert man.status_code == 201
    assert len(app_ctx.meta.sent_messages) == 2

    # Re-enable AI -> next message gets AI response again
    app_ctx.client.post(f"/api/conversations/{cid}/ai-toggle", headers=ret["headers"], json={"enabled": True})
    app_ctx.post_webhook(
        "whatsapp",
        {
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "metadata": {"phone_number_id": "wa_in_1"},
                                "contacts": [{"wa_id": "9779812345678", "profile": {"name": "Gita"}}],
                                "messages": [{"id": "m3", "from": "9779812345678", "type": "text", "text": {"body": "Thanks!"}}],
                            }
                        }
                    ]
                }
            ]
        },
    )
    app_ctx.client.post("/api/internal/process-jobs", headers={"Authorization": "Bearer test_cron_secret"})
    assert len(app_ctx.meta.sent_messages) == 3


def test_real_analytics_and_customer_notes(app_ctx):
    ret = app_ctx.register_retailer("stats@store.com", "Stats Shop")
    p1 = app_ctx.client.post(
        "/api/products", headers=ret["headers"], json={"name": "Kurta", "price": 1500, "stockQuantity": 10}
    ).get_json()["product"]
    p2 = app_ctx.client.post(
        "/api/products", headers=ret["headers"], json={"name": "Scarf", "price": 500, "stockQuantity": 2}
    ).get_json()["product"]

    app_ctx.client.post(
        "/api/orders",
        headers=ret["headers"],
        json={"items": [{"productId": p1["id"], "quantity": 2}], "customerName": "Maya", "deliveryAddress": "Biratnagar"},
    )
    rej_ord = app_ctx.client.post(
        "/api/orders",
        headers=ret["headers"],
        json={"items": [{"productId": p2["id"], "quantity": 1}], "customerName": "Hari", "deliveryAddress": "Dharan"},
    ).get_json()["order"]
    app_ctx.client.post(f"/api/orders/{rej_ord['id']}/reject", headers=ret["headers"], json={"reason": "Test reject"})

    summary = app_ctx.client.get("/api/dashboard/summary", headers=ret["headers"]).get_json()
    assert summary["totalSales"] == 3000.0  # rejected order excluded
    assert summary["totalOrders"] == 2
    assert summary["pendingOrders"] == 1
    assert summary["totalProducts"] == 2
    assert summary["lowStockProducts"] == 1  # Scarf stock=2 <= threshold=5

    analytics = app_ctx.client.get("/api/analytics", headers=ret["headers"]).get_json()
    assert analytics["totalRevenue"] == 3000.0
    assert analytics["topProducts"][0]["productName"] == "Kurta"
    assert analytics["topProducts"][0]["quantitySold"] == 2

    custs = app_ctx.client.get("/api/customers", headers=ret["headers"]).get_json()["customers"]
    assert len(custs) == 2
    cid = custs[0]["id"]
    upd = app_ctx.client.put(f"/api/customers/{cid}", headers=ret["headers"], json={"notes": "VIP repeat buyer"})
    assert upd.status_code == 200
    assert upd.get_json()["customer"]["notes"] == "VIP repeat buyer"
