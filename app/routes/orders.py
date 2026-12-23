"""Order management, quote calculation, approval/rejection, status transitions, and history."""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from app.repositories.orders import ORDER_STATUS_LABELS, ORDER_STATUSES, get_order, get_order_history, list_orders
from app.repositories.webhooks import list_notification_logs
from app.security import rate_limit, require_auth
from app.services.notification_service import send_order_status_notification
from app.services.order_service import calculate_order_quote, create_validated_order, transition_order_status

orders_bp = Blueprint("orders", __name__, url_prefix="/api/orders")


@orders_bp.get("")
@require_auth()
@rate_limit()
def api_list_orders():
    db = current_app.extensions["db"]
    orders = list_orders(
        db,
        g.retailer_id,
        status=request.args.get("status", ""),
        platform=request.args.get("platform", ""),
        customer_id=request.args.get("customerId", ""),
        query=request.args.get("q", ""),
        limit=int(request.args.get("limit", 200) or 200),
    )
    return jsonify(
        {
            "orders": orders,
            "count": len(orders),
            "statuses": [{"key": s, "label": ORDER_STATUS_LABELS[s]} for s in ORDER_STATUSES],
        }
    )


@orders_bp.post("/quote")
@require_auth()
@rate_limit()
def api_quote_order():
    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    try:
        quote = calculate_order_quote(db, g.retailer_id, body.get("items") or [])
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(quote), (200 if quote.get("ok") else 400)


@orders_bp.post("")
@require_auth()
@rate_limit()
def api_create_order():
    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    try:
        res = create_validated_order(
            db,
            g.retailer_id,
            requested_items=body.get("items") or [],
            customer_name=body.get("customerName", ""),
            delivery_address=body.get("deliveryAddress", ""),
            customer_phone=body.get("customerPhone", ""),
            payment_method=body.get("paymentMethod", "Cash on Delivery"),
            notes=body.get("notes", ""),
            platform=body.get("platform", "manual"),
            customer_id=body.get("customerId", ""),
            customer_confirmed=True,
            idempotency_key=body.get("idempotencyKey", ""),
            source="manual_dashboard",
            actor_uid=g.user_uid,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(res), (200 if res.get("duplicate") else 201)


@orders_bp.get("/<order_id>")
@require_auth()
def api_get_order(order_id: str):
    db = current_app.extensions["db"]
    order = get_order(db, g.retailer_id, order_id)
    if not order:
        return jsonify({"error": "Order not found."}), 404
    return jsonify(
        {
            "order": order,
            "history": get_order_history(db, g.retailer_id, order_id),
            "notifications": list_notification_logs(db, g.retailer_id, order_id=order_id, limit=50),
        }
    )


def _apply_transition(order_id: str, new_status: str, reason: str = "", note: str = ""):
    db = current_app.extensions["db"]
    cipher = current_app.extensions["token_cipher"]
    meta_client = current_app.extensions["meta_client"]
    rid = g.retailer_id

    def _notify(updated_order, target_status, rsn):
        return send_order_status_notification(db, cipher, meta_client, rid, updated_order, target_status, rsn)

    return transition_order_status(
        db,
        rid,
        order_id,
        new_status=new_status,
        actor_uid=g.user_uid,
        reason=reason,
        note=note,
        notify_callback=_notify,
    )


@orders_bp.post("/<order_id>/accept")
@require_auth()
@rate_limit()
def api_accept_order(order_id: str):
    body = request.get_json(silent=True) or {}
    try:
        res = _apply_transition(order_id, "accepted", note=body.get("note", ""))
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(res)


@orders_bp.post("/<order_id>/reject")
@require_auth()
@rate_limit()
def api_reject_order(order_id: str):
    body = request.get_json(silent=True) or {}
    reason = body.get("reason", "").strip()
    if not reason:
        return jsonify({"error": "Please provide a rejection reason."}), 400
    try:
        res = _apply_transition(order_id, "rejected", reason=reason, note=body.get("note", ""))
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(res)


@orders_bp.post("/<order_id>/status")
@require_auth()
@rate_limit()
def api_update_order_status(order_id: str):
    body = request.get_json(silent=True) or {}
    target = (body.get("status") or "").strip().lower()
    if not target:
        return jsonify({"error": "Target status is required."}), 400
    try:
        res = _apply_transition(
            order_id,
            target,
            reason=body.get("reason", ""),
            note=body.get("note", ""),
        )
    except LookupError as exc:
        return jsonify({"error": str(exc)}), 404
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(res)
