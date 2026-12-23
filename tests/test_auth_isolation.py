"""Authentication, cross-retailer isolation, secret hygiene, and security header tests."""

from __future__ import annotations

import json


def test_unauthenticated_requests_rejected(app_ctx):
    c = app_ctx.client
    for path in ("/api/products", "/api/orders", "/api/conversations", "/api/dashboard/summary", "/api/auth/me"):
        r = c.get(path)
        assert r.status_code == 401, f"{path} returned {r.status_code}"


def test_public_config_never_exposes_secrets(app_ctx):
    r = app_ctx.client.get("/api/config/public")
    assert r.status_code == 200
    raw = json.dumps(r.get_json())
    assert "fake-gemini-key-test" not in raw
    assert "test_meta_secret" not in raw
    assert "test_verify_token" not in raw
    assert "test_cron_secret" not in raw
    assert r.headers.get("X-Content-Type-Options") == "nosniff"
    assert r.headers.get("X-Frame-Options") == "DENY"


def test_cross_retailer_isolation_strict(app_ctx):
    ret_a = app_ctx.register_retailer("a@store.com", "Store A")
    ret_b = app_ctx.register_retailer("b@store.com", "Store B")

    # Retailer A creates a product and order
    prod = app_ctx.client.post(
        "/api/products",
        headers=ret_a["headers"],
        json={"name": "Secret Jacket A", "price": 4500, "stockQuantity": 10},
    )
    assert prod.status_code == 201
    pid_a = prod.get_json()["product"]["id"]

    ord_r = app_ctx.client.post(
        "/api/orders",
        headers=ret_a["headers"],
        json={
            "items": [{"productId": pid_a, "quantity": 1}],
            "customerName": "Sita",
            "deliveryAddress": "Janakpur",
        },
    )
    assert ord_r.status_code == 201
    oid_a = ord_r.get_json()["order"]["id"]

    # Retailer B cannot list, read, modify, or delete Retailer A's product or order
    assert app_ctx.client.get("/api/products", headers=ret_b["headers"]).get_json()["products"] == []
    assert app_ctx.client.get(f"/api/products/{pid_a}", headers=ret_b["headers"]).status_code == 404
    assert app_ctx.client.put(f"/api/products/{pid_a}", headers=ret_b["headers"], json={"price": 1}).status_code == 404
    assert app_ctx.client.delete(f"/api/products/{pid_a}", headers=ret_b["headers"]).status_code == 404
    assert app_ctx.client.get(f"/api/orders/{oid_a}", headers=ret_b["headers"]).status_code == 404
    assert app_ctx.client.post(f"/api/orders/{oid_a}/accept", headers=ret_b["headers"]).status_code == 404

    # Attempting to spoof Retailer A's ID via header or query string is rejected with 403
    spoof_h = {**ret_b["headers"], "X-Retailer-Id": ret_a["retailerId"]}
    assert app_ctx.client.get("/api/products", headers=spoof_h).status_code == 403
    assert app_ctx.client.get(f"/api/products?retailerId={ret_a['retailerId']}", headers=ret_b["headers"]).status_code == 403


def test_security_rules_enforce_isolation():
    with open("database.rules.json", "r", encoding="utf-8") as fh:
        rules = json.load(fh)
    root = rules["rules"]
    assert root[".read"] is False and root[".write"] is False
    rp = root["retail_platform"]
    assert rp["social_accounts"]["$retailerId"][".read"] is False
    assert rp["webhook_events"][".read"] is False
    assert rp["orders"]["$retailerId"][".write"] is False
    assert "auth.token.retailerId == $retailerId" in rp["orders"]["$retailerId"][".read"]
    assert "auth.token.retailerId == $retailerId" in rp["retailers"]["$retailerId"][".read"]
