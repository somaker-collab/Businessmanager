"""Unified social inbox and customer management endpoints."""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from app.repositories.conversations import (
    append_message,
    get_conversation,
    get_customer,
    list_conversations,
    list_customers,
    list_messages,
    update_conversation_state,
    update_customer,
)
from app.repositories.orders import list_orders
from app.repositories.retailers import get_social_credentials, record_social_event
from app.security import rate_limit, require_auth, sanitize_text
from app.services.meta_service import MetaAPIError

inbox_bp = Blueprint("inbox", __name__, url_prefix="/api")


@inbox_bp.get("/conversations")
@require_auth()
@rate_limit()
def api_list_conversations():
    db = current_app.extensions["db"]
    convs = list_conversations(
        db,
        g.retailer_id,
        platform=request.args.get("platform", ""),
        query=request.args.get("q", ""),
        needs_attention=request.args.get("needsAttention") == "true",
        limit=int(request.args.get("limit", 100) or 100),
    )
    return jsonify({"conversations": convs, "count": len(convs)})


@inbox_bp.get("/conversations/<conversation_id>")
@require_auth()
def api_get_conversation(conversation_id: str):
    db = current_app.extensions["db"]
    conv = get_conversation(db, g.retailer_id, conversation_id)
    if not conv:
        return jsonify({"error": "Conversation not found."}), 404
    msgs = list_messages(db, g.retailer_id, conversation_id, limit=int(request.args.get("limit", 80) or 80))
    customer = get_customer(db, g.retailer_id, conv.get("customerId", ""))
    orders = list_orders(db, g.retailer_id, customer_id=conv.get("customerId", ""), limit=20)
    if request.args.get("markRead") == "true":
        conv = update_conversation_state(db, g.retailer_id, conversation_id, {"unreadCount": 0}) or conv
    return jsonify({"conversation": conv, "messages": msgs, "customer": customer, "orders": orders})


@inbox_bp.post("/conversations/<conversation_id>/messages")
@require_auth()
@rate_limit()
def api_send_manual_message(conversation_id: str):
    db = current_app.extensions["db"]
    cipher = current_app.extensions["token_cipher"]
    meta_client = current_app.extensions["meta_client"]

    conv = get_conversation(db, g.retailer_id, conversation_id)
    if not conv:
        return jsonify({"error": "Conversation not found."}), 404

    body = request.get_json(silent=True) or {}
    text = sanitize_text(body.get("text"), 4000)
    image_url = sanitize_text(body.get("imageUrl"), 1000)
    pause_ai = bool(body.get("pauseAi", True))

    if not text and not image_url:
        return jsonify({"error": "Message text or imageUrl is required."}), 400

    platform = conv.get("platform", "")
    recipient = conv.get("externalCustomerId", "")
    ext_msg_id = ""
    delivery_status = "sent"
    send_error = ""

    creds = get_social_credentials(db, cipher, g.retailer_id, platform)
    if creds:
        try:
            if image_url:
                res = meta_client.send_image(platform, recipient, image_url, text, creds)
            else:
                res = meta_client.send_text(platform, recipient, text, creds)
            ext_msg_id = res.get("externalMessageId", "")
            record_social_event(db, g.retailer_id, platform)
        except MetaAPIError as exc:
            delivery_status = "failed"
            send_error = exc.message
            record_social_event(db, g.retailer_id, platform, error=exc.message)
    else:
        delivery_status = "failed"
        send_error = f"{platform.title()} is not connected."

    msg = append_message(
        db,
        g.retailer_id,
        conversation_id,
        direction="outbound",
        sender_type="human",
        text=text,
        platform=platform,
        external_message_id=ext_msg_id,
        media_url=image_url,
        media_type="image" if image_url else "",
        delivery_status=delivery_status,
        metadata={"actorUid": g.user_uid, "error": send_error} if send_error else {"actorUid": g.user_uid},
    )

    if pause_ai:
        update_conversation_state(
            db,
            g.retailer_id,
            conversation_id,
            {"humanTakeover": True, "aiEnabled": False, "needsHumanAttention": False},
        )

    status_code = 201 if delivery_status == "sent" else 207
    return jsonify({"message": msg, "deliveryStatus": delivery_status, "error": send_error}), status_code


@inbox_bp.post("/conversations/<conversation_id>/takeover")
@require_auth()
def api_takeover_conversation(conversation_id: str):
    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    takeover = bool(body.get("takeover", True))
    updates = {
        "humanTakeover": takeover,
        "aiEnabled": not takeover if "aiEnabled" not in body else bool(body["aiEnabled"]),
        "needsHumanAttention": False,
    }
    conv = update_conversation_state(db, g.retailer_id, conversation_id, updates)
    if not conv:
        return jsonify({"error": "Conversation not found."}), 404
    return jsonify({"conversation": conv})


@inbox_bp.post("/conversations/<conversation_id>/ai-toggle")
@require_auth()
def api_toggle_conversation_ai(conversation_id: str):
    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    enabled = bool(body.get("enabled", True))
    conv = update_conversation_state(
        db,
        g.retailer_id,
        conversation_id,
        {"aiEnabled": enabled, "humanTakeover": not enabled, "needsHumanAttention": False},
    )
    if not conv:
        return jsonify({"error": "Conversation not found."}), 404
    return jsonify({"conversation": conv})


@inbox_bp.get("/customers")
@require_auth()
@rate_limit()
def api_list_customers():
    db = current_app.extensions["db"]
    customers = list_customers(
        db,
        g.retailer_id,
        query=request.args.get("q", ""),
        platform=request.args.get("platform", ""),
        limit=int(request.args.get("limit", 200) or 200),
    )
    return jsonify({"customers": customers, "count": len(customers)})


@inbox_bp.get("/customers/<customer_id>")
@require_auth()
def api_get_customer(customer_id: str):
    db = current_app.extensions["db"]
    cust = get_customer(db, g.retailer_id, customer_id)
    if not cust:
        return jsonify({"error": "Customer not found."}), 404
    orders = list_orders(db, g.retailer_id, customer_id=customer_id, limit=50)
    return jsonify({"customer": cust, "orders": orders})


@inbox_bp.put("/customers/<customer_id>")
@inbox_bp.patch("/customers/<customer_id>")
@require_auth()
def api_update_customer(customer_id: str):
    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    cust = update_customer(db, g.retailer_id, customer_id, body)
    if not cust:
        return jsonify({"error": "Customer not found."}), 404
    return jsonify({"customer": cust})
