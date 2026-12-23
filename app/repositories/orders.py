"""Orders, status transitions, order history, drafts, and idempotency repository."""

from __future__ import annotations

import hashlib
import secrets
from typing import Any, Dict, List, Optional

from app.repositories.base import ROOT, collection_path, log_audit, now_ms, retailer_path, round_money, server_ts
from app.security import sanitize_firebase_key, sanitize_text

ORDER_STATUSES = (
    "pending_confirmation",
    "accepted",
    "rejected",
    "processing",
    "ready_for_dispatch",
    "shipped",
    "out_for_delivery",
    "delivered",
    "cancelled",
)

ORDER_STATUS_LABELS = {
    "pending_confirmation": "Pending confirmation",
    "accepted": "Accepted",
    "rejected": "Rejected",
    "processing": "Processing",
    "ready_for_dispatch": "Ready for dispatch",
    "shipped": "Shipped",
    "out_for_delivery": "Out for delivery",
    "delivered": "Delivered",
    "cancelled": "Cancelled",
}

ALLOWED_TRANSITIONS: Dict[str, tuple[str, ...]] = {
    "pending_confirmation": ("accepted", "rejected", "cancelled"),
    "accepted": ("processing", "cancelled"),
    "processing": ("ready_for_dispatch", "cancelled"),
    "ready_for_dispatch": ("shipped", "cancelled"),
    "shipped": ("out_for_delivery", "delivered"),
    "out_for_delivery": ("delivered",),
    "delivered": (),
    "rejected": (),
    "cancelled": (),
}

RESTOCK_TARGET_STATUSES = ("rejected", "cancelled")


def next_order_number(db: Any, retailer_id: str) -> str:
    """Atomically increment per-retailer order number sequence (e.g. ORD-1001)."""
    settings = db.get(retailer_path(retailer_id, "settings")) or {}
    prefix = sanitize_text(settings.get("orderPrefix", "ORD"), 10).upper() or "ORD"
    seq_path = retailer_path(retailer_id, "settings", "orderCounter")

    def _inc(cur: Any) -> int:
        base = 1000 if cur is None else int(cur)
        return base + 1

    num = db.transaction(seq_path, _inc)
    return f"{prefix}-{num}"


def make_idempotency_key(retailer_id: str, customer_id: str, fingerprint: str) -> str:
    raw = f"{retailer_id}|{customer_id}|{fingerprint}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def get_idempotent_order_id(db: Any, retailer_id: str, idempotency_key: str) -> Optional[str]:
    if not idempotency_key:
        return None
    record = db.get(f"{ROOT}/order_idempotency/{retailer_id}/{sanitize_firebase_key(idempotency_key)}")
    if isinstance(record, dict) and record.get("orderId"):
        return str(record["orderId"])
    return None


def save_idempotency_key(db: Any, retailer_id: str, idempotency_key: str, order_id: str) -> None:
    if not idempotency_key:
        return
    db.set(
        f"{ROOT}/order_idempotency/{retailer_id}/{sanitize_firebase_key(idempotency_key)}",
        {"orderId": order_id, "createdAt": now_ms()},
    )


def save_order_draft(db: Any, retailer_id: str, draft: Dict[str, Any]) -> Dict[str, Any]:
    token = draft.get("draftToken") or f"drf_{secrets.token_hex(6)}"
    draft_record = dict(draft)
    draft_record["draftToken"] = token
    draft_record["createdAt"] = now_ms()
    draft_record["expiresAt"] = now_ms() + 30 * 60 * 1000  # 30 minutes
    db.set(f"{ROOT}/order_drafts/{retailer_id}/{token}", draft_record)
    return draft_record


def get_order_draft(db: Any, retailer_id: str, draft_token: str) -> Optional[Dict[str, Any]]:
    if not draft_token:
        return None
    draft = db.get(f"{ROOT}/order_drafts/{retailer_id}/{sanitize_firebase_key(draft_token)}")
    if not draft:
        return None
    if int(draft.get("expiresAt", 0)) < now_ms():
        return None
    return draft


def delete_order_draft(db: Any, retailer_id: str, draft_token: str) -> None:
    if draft_token:
        db.delete(f"{ROOT}/order_drafts/{retailer_id}/{sanitize_firebase_key(draft_token)}")


def create_order_record(
    db: Any,
    retailer_id: str,
    order_data: Dict[str, Any],
    actor_uid: str = "ai",
) -> Dict[str, Any]:
    order_id = f"ord_{secrets.token_hex(5)}"
    order_number = next_order_number(db, retailer_id)
    ts = now_ms()

    record = {
        "id": order_id,
        "orderNumber": order_number,
        "retailerId": retailer_id,
        "customerId": sanitize_text(order_data.get("customerId"), 120),
        "customerName": sanitize_text(order_data.get("customerName"), 140),
        "customerPhone": sanitize_text(order_data.get("customerPhone"), 40),
        "deliveryAddress": sanitize_text(order_data.get("deliveryAddress"), 400),
        "platform": sanitize_text(order_data.get("platform"), 30) or "manual",
        "externalCustomerId": sanitize_text(order_data.get("externalCustomerId"), 140),
        "conversationId": sanitize_text(order_data.get("conversationId"), 140),
        "items": order_data.get("items") or [],
        "subtotal": round_money(order_data.get("subtotal", 0)),
        "discountTotal": round_money(order_data.get("discountTotal", 0)),
        "deliveryCharge": round_money(order_data.get("deliveryCharge", 0)),
        "totalAmount": round_money(order_data.get("totalAmount", 0)),
        "currency": sanitize_text(order_data.get("currency"), 8) or "NPR",
        "paymentMethod": sanitize_text(order_data.get("paymentMethod"), 80) or "Cash on Delivery",
        "paymentStatus": sanitize_text(order_data.get("paymentStatus"), 40) or "pending",
        "notes": sanitize_text(order_data.get("notes"), 500),
        "status": "pending_confirmation",
        "statusLabel": ORDER_STATUS_LABELS["pending_confirmation"],
        "rejectionReason": "",
        "stockReserved": bool(order_data.get("stockReserved", True)),
        "stockRestored": False,
        "customerConfirmed": bool(order_data.get("customerConfirmed", False)),
        "source": sanitize_text(order_data.get("source"), 40) or "ai_chat",
        "createdAt": ts,
        "updatedAt": ts,
        "serverTimestamp": server_ts(db),
    }

    db.set(collection_path("orders", retailer_id, order_id), record)
    append_order_history(
        db,
        retailer_id,
        order_id,
        from_status=None,
        to_status="pending_confirmation",
        actor_uid=actor_uid,
        note="Order submitted and awaiting retailer confirmation.",
    )
    log_audit(
        db,
        retailer_id,
        "order_created",
        actor_uid=actor_uid,
        target_type="order",
        target_id=order_id,
        metadata={"orderNumber": order_number, "total": record["totalAmount"], "platform": record["platform"]},
    )
    return record


def append_order_history(
    db: Any,
    retailer_id: str,
    order_id: str,
    from_status: Optional[str],
    to_status: str,
    actor_uid: str,
    note: str = "",
) -> None:
    db.push(
        collection_path("order_status_history", retailer_id, order_id),
        {
            "fromStatus": from_status or "",
            "toStatus": to_status,
            "toStatusLabel": ORDER_STATUS_LABELS.get(to_status, to_status),
            "actorUid": actor_uid,
            "note": sanitize_text(note, 400),
            "timestamp": now_ms(),
            "serverTimestamp": server_ts(db),
        },
    )


def get_order(db: Any, retailer_id: str, order_id: str) -> Optional[Dict[str, Any]]:
    raw = db.get(collection_path("orders", retailer_id, order_id))
    if not raw or not isinstance(raw, dict):
        return None
    item = dict(raw)
    item.setdefault("id", order_id)
    item["allowedNextStatuses"] = list(ALLOWED_TRANSITIONS.get(item.get("status", ""), ()))
    return item


def get_order_by_number(db: Any, retailer_id: str, order_number: str) -> Optional[Dict[str, Any]]:
    target = (order_number or "").strip().upper()
    if not target:
        return None
    raw = db.get(collection_path("orders", retailer_id)) or {}
    for oid, odata in raw.items():
        if isinstance(odata, dict) and str(odata.get("orderNumber", "")).upper() == target:
            item = dict(odata)
            item.setdefault("id", oid)
            item["allowedNextStatuses"] = list(ALLOWED_TRANSITIONS.get(item.get("status", ""), ()))
            return item
    return None


def get_order_history(db: Any, retailer_id: str, order_id: str) -> List[Dict[str, Any]]:
    raw = db.get(collection_path("order_status_history", retailer_id, order_id)) or {}
    items = []
    for hid, entry in raw.items():
        if isinstance(entry, dict):
            e = dict(entry)
            e["id"] = hid
            items.append(e)
    items.sort(key=lambda x: x.get("timestamp", 0))
    return items


def list_orders(
    db: Any,
    retailer_id: str,
    status: str = "",
    platform: str = "",
    customer_id: str = "",
    query: str = "",
    limit: int = 200,
) -> List[Dict[str, Any]]:
    raw = db.get(collection_path("orders", retailer_id)) or {}
    q = (query or "").strip().lower()
    st_filter = (status or "").strip().lower()
    pl_filter = (platform or "").strip().lower()
    results: List[Dict[str, Any]] = []

    for oid, odata in raw.items():
        if not isinstance(odata, dict):
            continue
        item = dict(odata)
        item.setdefault("id", oid)
        if st_filter and st_filter != "all" and item.get("status", "").lower() != st_filter:
            continue
        if pl_filter and pl_filter != "all" and item.get("platform", "").lower() != pl_filter:
            continue
        if customer_id and item.get("customerId") != customer_id:
            continue
        if q:
            hay = " ".join(
                [
                    item.get("orderNumber", ""),
                    item.get("customerName", ""),
                    item.get("customerPhone", ""),
                    item.get("deliveryAddress", ""),
                    " ".join(i.get("productName", "") for i in item.get("items") or []),
                ]
            ).lower()
            if q not in hay:
                continue
        item["allowedNextStatuses"] = list(ALLOWED_TRANSITIONS.get(item.get("status", ""), ()))
        results.append(item)

    results.sort(key=lambda o: o.get("createdAt", 0), reverse=True)
    return results[: max(1, min(limit, 500))]
