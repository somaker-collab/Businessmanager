"""Product CRUD, variants, low-stock alerts, price updates, knowledge, and AI instructions tests."""

from __future__ import annotations

from app.services.gemini_service import execute_tool


def test_product_crud_variants_and_live_ai_price_update(app_ctx):
    ret = app_ctx.register_retailer("shoes@store.com", "Janakpur Shoe House")

    # Category creation
    cat = app_ctx.client.post("/api/categories", headers=ret["headers"], json={"name": "Footwear"})
    assert cat.status_code == 201

    # Add product with variants
    create = app_ctx.client.post(
        "/api/products",
        headers=ret["headers"],
        json={
            "name": "Nike Air Shoes",
            "description": "Lightweight running shoes",
            "price": 3500,
            "discountPrice": 3200,
            "category": "Footwear",
            "sku": "NK-001",
            "lowStockThreshold": 5,
            "variants": [
                {"size": "8", "color": "Black", "stockQuantity": 2},
                {"size": "9", "color": "White", "stockQuantity": 6},
            ],
        },
    )
    assert create.status_code == 201
    prod = create.get_json()["product"]
    pid = prod["id"]
    assert prod["stockQuantity"] == 8
    assert prod["effectivePrice"] == 3200

    # AI search_products immediately sees current effective price
    res = execute_tool(
        "search_products", {"query": "nike"}, app_ctx.db, ret["retailerId"], "c1", "e1", "whatsapp", "", {}
    )
    assert res["count"] == 1
    assert res["products"][0]["currentPrice"] == 3200

    # Retailer updates price & removes discount -> AI immediately sees NPR 4100
    upd = app_ctx.client.put(
        f"/api/products/{pid}",
        headers=ret["headers"],
        json={"price": 4100, "discountPrice": None},
    )
    assert upd.status_code == 200
    res2 = execute_tool(
        "get_product_details", {"product_id": pid}, app_ctx.db, ret["retailerId"], "c1", "e1", "whatsapp", "", {}
    )
    assert res2["product"]["currentPrice"] == 4100

    # Check inventory by size
    inv = execute_tool(
        "check_inventory", {"product_id": pid, "size": "9"}, app_ctx.db, ret["retailerId"], "c1", "e1", "whatsapp", "", {}
    )
    assert inv["available"] is True
    assert inv["stockQuantity"] == 6

    # Archive product -> no longer appears in AI active search
    arch = app_ctx.client.delete(f"/api/products/{pid}", headers=ret["headers"])
    assert arch.status_code == 200
    res3 = execute_tool(
        "search_products", {"query": "nike"}, app_ctx.db, ret["retailerId"], "c1", "e1", "whatsapp", "", {}
    )
    assert res3["count"] == 0


def test_business_knowledge_and_instructions_roundtrip(app_ctx):
    ret = app_ctx.register_retailer("cloth@store.com", "Himalaya Clothing")

    k_resp = app_ctx.client.put(
        "/api/business-knowledge",
        headers=ret["headers"],
        json={
            "location": "New Road, Kathmandu",
            "deliveryAreas": "Kathmandu Valley, Pokhara, Janakpur",
            "defaultDeliveryCharge": 100,
            "freeDeliveryMinimum": 5000,
            "paymentMethods": "COD, eSewa, Fonepay",
            "returnPolicy": "7-day return on unused items.",
            "faqs": [{"question": "Do you deliver outside valley?", "answer": "Yes, in 2-3 business days."}],
        },
    )
    assert k_resp.status_code == 200
    assert k_resp.get_json()["knowledge"]["defaultDeliveryCharge"] == 100.0
    assert len(k_resp.get_json()["knowledge"]["faqs"]) == 1

    inst_text = "Always ask for customer size before preparing an order. Never give unauthorized discounts."
    i_resp = app_ctx.client.put("/api/ai-instructions", headers=ret["headers"], json={"text": inst_text})
    assert i_resp.status_code == 200
    assert i_resp.get_json()["instructions"]["text"] == inst_text

    # AI delivery tool reads updated values
    delivery = execute_tool(
        "get_delivery_information", {}, app_ctx.db, ret["retailerId"], "c1", "e1", "whatsapp", "", {}
    )
    assert delivery["defaultDeliveryCharge"] == 100.0
    assert "Kathmandu" in delivery["deliveryAreas"]
