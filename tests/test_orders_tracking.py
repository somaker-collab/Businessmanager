"""End-to-end AI order collection, atomic stock, duplicate prevention, transitions, and tracking tests."""

from __future__ import annotations

from app.repositories.conversations import get_or_create_conversation, upsert_customer
from app.repositories.products import get_product
from app.services.gemini_service import execute_tool
from app.services.order_service import create_validated_order


def test_full_order_flow_quote_confirm_track_and_notify(app_ctx):
    ret = app_ctx.register_retailer("orders@store.com", "Janakpur Footwear")
    app_ctx.client.put(
        "/api/business-knowledge",
        headers=ret["headers"],
        json={"defaultDeliveryCharge": 100, "freeDeliveryMinimum": 0},
    )
    app_ctx.client.post(
        "/api/social/accounts/whatsapp/connect",
        headers=ret["headers"],
        json={"accountId": "wa_ord_1", "accessToken": "tok_ord_secret_123"},
    )
    prod = app_ctx.client.post(
        "/api/products",
        headers=ret["headers"],
        json={
            "name": "Nike Shoes",
            "price": 3500,
            "variants": [{"size": "9", "color": "Black", "stockQuantity": 3}],
        },
    ).get_json()["product"]
    vid = prod["variants"][0]["id"]

    cust = upsert_customer(app_ctx.db, ret["retailerId"], "whatsapp", "9779800001111", name="Ram")
    conv = get_or_create_conversation(app_ctx.db, ret["retailerId"], "whatsapp", "9779800001111", cust)

    # 1. Server-calculated quote saves draft
    quote = execute_tool(
        "calculate_order_total",
        {"items": [{"product_id": prod["id"], "variant_id": vid, "quantity": 1}]},
        app_ctx.db,
        ret["retailerId"],
        cust["id"],
        "9779800001111",
        "whatsapp",
        conv["id"],
        {"enableOrderTaking": True},
    )
    assert quote["ok"] is True
    assert quote["subtotal"] == 3500.0
    assert quote["deliveryCharge"] == 100.0
    assert quote["totalAmount"] == 3600.0
    draft_token = quote["draftToken"]

    # 2. Confirmed order reserves stock atomically (ignores fake Gemini price)
    created = execute_tool(
        "create_order",
        {
            "draft_token": draft_token,
            "customer_name": "Ram",
            "delivery_address": "Janakpur",
            "confirmed": True,
            "totalAmount": 1,  # malicious spoofed total must be ignored!
        },
        app_ctx.db,
        ret["retailerId"],
        cust["id"],
        "9779800001111",
        "whatsapp",
        conv["id"],
        {"enableOrderTaking": True},
    )
    assert created["ok"] is True
    assert created["totalAmount"] == 3600.0
    assert created["orderNumber"].startswith("ORD-")
    assert get_product(app_ctx.db, ret["retailerId"], prod["id"])["stockQuantity"] == 2

    # 3. Customer order tracking returns real status
    tracked = execute_tool(
        "get_order_status",
        {"order_number": created["orderNumber"]},
        app_ctx.db,
        ret["retailerId"],
        cust["id"],
        "9779800001111",
        "whatsapp",
        conv["id"],
        {},
    )
    assert tracked["found"] is True
    assert tracked["status"] == "pending_confirmation"

    # Other customer cannot view Ram's order
    other_tracked = execute_tool(
        "get_order_status",
        {"order_number": created["orderNumber"]},
        app_ctx.db,
        ret["retailerId"],
        "cust_whatsapp_stranger",
        "stranger",
        "whatsapp",
        "",
        {},
    )
    assert other_tracked["found"] is False

    # 4. Retailer lists order, tests invalid jump, then accepts & ships -> WhatsApp notifications sent
    order_id = app_ctx.client.get("/api/orders", headers=ret["headers"]).get_json()["orders"][0]["id"]
    bad_jump = app_ctx.client.post(
        f"/api/orders/{order_id}/status", headers=ret["headers"], json={"status": "delivered"}
    )
    assert bad_jump.status_code == 400

    acc = app_ctx.client.post(f"/api/orders/{order_id}/accept", headers=ret["headers"], json={})
    assert acc.status_code == 200
    assert acc.get_json()["order"]["status"] == "accepted"
    assert acc.get_json()["notification"]["status"] == "sent"
    assert "accepted" in app_ctx.meta.sent_messages[-1]["text"].lower()

    # Notification failure is logged gracefully without breaking transition
    app_ctx.meta.fail_next = "Meta temporary error"
    proc = app_ctx.client.post(
        f"/api/orders/{order_id}/status", headers=ret["headers"], json={"status": "processing"}
    )
    assert proc.status_code == 200
    assert proc.get_json()["order"]["status"] == "processing"
    assert proc.get_json()["notification"]["status"] == "failed"


def test_duplicate_prevention_oversell_block_and_stock_restore_on_reject(app_ctx):
    ret = app_ctx.register_retailer("stock@store.com", "Stock Shop")
    prod = app_ctx.client.post(
        "/api/products",
        headers=ret["headers"],
        json={"name": "Last Watch", "price": 2000, "stockQuantity": 1},
    ).get_json()["product"]

    # First order succeeds using idempotency key
    o1 = create_validated_order(
        app_ctx.db,
        ret["retailerId"],
        [{"productId": prod["id"], "quantity": 1}],
        "Asha",
        "Pokhara",
        customer_confirmed=True,
        idempotency_key="idem_unique_1",
        source="ai_chat",
    )
    assert o1["ok"] is True and o1["duplicate"] is False
    assert get_product(app_ctx.db, ret["retailerId"], prod["id"])["stockQuantity"] == 0

    # Duplicate request returns existing order without overselling
    o1_dup = create_validated_order(
        app_ctx.db,
        ret["retailerId"],
        [{"productId": prod["id"], "quantity": 1}],
        "Asha",
        "Pokhara",
        customer_confirmed=True,
        idempotency_key="idem_unique_1",
        source="ai_chat",
    )
    assert o1_dup["duplicate"] is True
    assert o1_dup["order"]["id"] == o1["order"]["id"]

    # Separate order cannot oversell
    try:
        create_validated_order(
            app_ctx.db,
            ret["retailerId"],
            [{"productId": prod["id"], "quantity": 1}],
            "Bikash",
            "Lalitpur",
            customer_confirmed=True,
            source="ai_chat",
        )
        assert False, "Expected ValueError on oversell"
    except ValueError as exc:
        assert "stock" in str(exc).lower()

    # Rejecting order automatically restores inventory to 1
    rej = app_ctx.client.post(
        f"/api/orders/{o1['order']['id']}/reject",
        headers=ret["headers"],
        json={"reason": "Customer requested cancellation"},
    )
    assert rej.status_code == 200
    assert get_product(app_ctx.db, ret["retailerId"], prod["id"])["stockQuantity"] == 1


def test_concurrent_order_prevents_oversell(app_ctx):
    import threading

    ret = app_ctx.register_retailer("race@store.com", "Race Shop")
    prod = app_ctx.client.post(
        "/api/products",
        headers=ret["headers"],
        json={"name": "Limited Sneaker", "price": 4500, "stockQuantity": 1},
    ).get_json()["product"]

    results = []
    lock = threading.Lock()

    def buy(buyer_name: str):
        try:
            res = create_validated_order(
                app_ctx.db,
                ret["retailerId"],
                [{"productId": prod["id"], "quantity": 1}],
                buyer_name,
                "Kathmandu",
                customer_confirmed=True,
                source="ai_chat",
            )
            with lock:
                results.append(("ok", res["order"]["orderNumber"]))
        except ValueError as exc:
            with lock:
                results.append(("err", str(exc)))

    t1 = threading.Thread(target=buy, args=("Buyer One",))
    t2 = threading.Thread(target=buy, args=("Buyer Two",))
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    ok_count = sum(1 for k, _ in results if k == "ok")
    err_count = sum(1 for k, _ in results if k == "err")
    assert ok_count == 1
    assert err_count == 1
    assert get_product(app_ctx.db, ret["retailerId"], prod["id"])["stockQuantity"] == 0

