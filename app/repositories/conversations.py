"""Customers, unified conversations, and messages repository."""

from __future__ import annotations

import secrets
from typing import Any, Dict, List, Optional

from app.repositories.base import collection_path, now_ms, round_money, server_ts
from app.security import sanitize_firebase_key, sanitize_text


def make_customer_id(platform: str, external_id: str) -> str:
    return f"cust_{platform}_{sanitize_firebase_key(external_id)}"


def make_conversation_id(platform: str, external_id: str) -> str:
    return f"conv_{platform}_{sanitize_firebase_key(external_id)}"


def upsert_customer(
    db: Any,
    retailer_id: str,
    platform: str,
    external_id: str,
    name: str = "",
    phone: str = "",
    address: str = "",
    email: str = "",
) -> Dict[str, Any]:
    cid = make_customer_id(platform, external_id)
    path = collection_path("customers", retailer_id, cid)
    existing = db.get(path) or {}
    ts = now_ms()

    record = {
        "id": cid,
        "platform": platform,
        "externalId": sanitize_text(external_id, 140),
        "name": sanitize_text(name, 140) or existing.get("name") or f"Customer ({external_id[-4:]})",
        "phone": sanitize_text(phone, 40) or existing.get("phone", ""),
        "email": sanitize_text(email, 160) or existing.get("email", ""),
        "addresses": list(existing.get("addresses") or []),
        "notes": existing.get("notes", ""),
        "totalOrders": int(existing.get("totalOrders", 0)),
        "totalSpent": round_money(existing.get("totalSpent", 0)),
        "lastMessageAt": existing.get("lastMessageAt", ts),
        "createdAt": existing.get("createdAt", ts),
        "updatedAt": ts,
    }
    clean_addr = sanitize_text(address, 400)
    if clean_addr and clean_addr not in record["addresses"]:
        record["addresses"].append(clean_addr)
        record["addresses"] = record["addresses"][-10:]

    db.set(path, record)
    return record


def get_customer(db: Any, retailer_id: str, customer_id: str) -> Optional[Dict[str, Any]]:
    raw = db.get(collection_path("customers", retailer_id, customer_id))
    if not raw or not isinstance(raw, dict):
        return None
    item = dict(raw)
    item.setdefault("id", customer_id)
    return item


def update_customer(db: Any, retailer_id: str, customer_id: str, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    path = collection_path("customers", retailer_id, customer_id)
    existing = db.get(path)
    if not existing or not isinstance(existing, dict):
        return None
    updates: Dict[str, Any] = {"updatedAt": now_ms()}
    for key, max_len in (("name", 140), ("phone", 40), ("email", 160), ("notes", 2000)):
        if key in data:
            updates[key] = sanitize_text(data[key], max_len)
    if isinstance(data.get("addresses"), list):
        updates["addresses"] = [sanitize_text(a, 400) for a in data["addresses"][:10] if sanitize_text(a, 400)]
    db.update(path, updates)
    return get_customer(db, retailer_id, customer_id)


def record_customer_order_stats(
    db: Any,
    retailer_id: str,
    customer_id: str,
    amount_delta: float,
    order_count_delta: int = 1,
) -> None:
    if not customer_id:
        return
    path = collection_path("customers", retailer_id, customer_id)

    def _mutate(cur: Any) -> Any:
        if not cur or not isinstance(cur, dict):
            return cur
        cur = dict(cur)
        cur["totalOrders"] = max(0, int(cur.get("totalOrders", 0)) + order_count_delta)
        cur["totalSpent"] = max(0.0, round_money(float(cur.get("totalSpent", 0)) + amount_delta))
        cur["updatedAt"] = now_ms()
        return cur

    db.transaction(path, _mutate)


def list_customers(db: Any, retailer_id: str, query: str = "", platform: str = "", limit: int = 200) -> List[Dict[str, Any]]:
    raw = db.get(collection_path("customers", retailer_id)) or {}
    q = (query or "").strip().lower()
    pf = (platform or "").strip().lower()
    items = []
    for cid, cdata in raw.items():
        if not isinstance(cdata, dict):
            continue
        item = dict(cdata)
        item.setdefault("id", cid)
        if pf and pf != "all" and item.get("platform", "").lower() != pf:
            continue
        if q:
            hay = " ".join([item.get("name", ""), item.get("phone", ""), item.get("externalId", ""), item.get("email", "")]).lower()
            if q not in hay:
                continue
        items.append(item)
    items.sort(key=lambda c: c.get("lastMessageAt", 0), reverse=True)
    return items[: max(1, min(limit, 500))]


def get_or_create_conversation(
    db: Any,
    retailer_id: str,
    platform: str,
    external_id: str,
    customer: Dict[str, Any],
    default_ai_enabled: bool = True,
) -> Dict[str, Any]:
    conv_id = make_conversation_id(platform, external_id)
    path = collection_path("conversations", retailer_id, conv_id)
    existing = db.get(path)
    ts = now_ms()
    if existing and isinstance(existing, dict):
        # Refresh customer display name if updated
        if customer.get("name") and customer["name"] != existing.get("customerName"):
            db.update(path, {"customerName": customer["name"], "updatedAt": ts})
            existing["customerName"] = customer["name"]
        existing.setdefault("id", conv_id)
        return existing

    conv = {
        "id": conv_id,
        "retailerId": retailer_id,
        "platform": platform,
        "customerId": customer["id"],
        "externalCustomerId": sanitize_text(external_id, 140),
        "customerName": customer.get("name", ""),
        "lastMessage": "",
        "lastMessageDirection": "",
        "lastMessageAt": ts,
        "lastCustomerMessageAt": ts,
        "unreadCount": 0,
        "aiEnabled": bool(default_ai_enabled),
        "humanTakeover": False,
        "aiHandledCount": 0,
        "humanHandledCount": 0,
        "needsHumanAttention": False,
        "status": "open",
        "responseTimesMs": [],
        "createdAt": ts,
        "updatedAt": ts,
    }
    db.set(path, conv)
    return conv


def get_conversation(db: Any, retailer_id: str, conversation_id: str) -> Optional[Dict[str, Any]]:
    raw = db.get(collection_path("conversations", retailer_id, conversation_id))
    if not raw or not isinstance(raw, dict):
        return None
    item = dict(raw)
    item.setdefault("id", conversation_id)
    return item


def list_conversations(
    db: Any,
    retailer_id: str,
    platform: str = "",
    query: str = "",
    needs_attention: bool = False,
    limit: int = 100,
) -> List[Dict[str, Any]]:
    raw = db.get(collection_path("conversations", retailer_id)) or {}
    q = (query or "").strip().lower()
    pf = (platform or "").strip().lower()
    items = []
    for cid, cdata in raw.items():
        if not isinstance(cdata, dict):
            continue
        item = dict(cdata)
        item.setdefault("id", cid)
        if pf and pf != "all" and item.get("platform", "").lower() != pf:
            continue
        if needs_attention and not item.get("needsHumanAttention"):
            continue
        if q:
            hay = " ".join([item.get("customerName", ""), item.get("externalCustomerId", ""), item.get("lastMessage", "")]).lower()
            if q not in hay:
                continue
        items.append(item)
    items.sort(key=lambda c: c.get("lastMessageAt", 0), reverse=True)
    return items[: max(1, min(limit, 300))]


def append_message(
    db: Any,
    retailer_id: str,
    conversation_id: str,
    direction: str,  # "inbound" | "outbound"
    sender_type: str,  # "customer" | "ai" | "human" | "system"
    text: str,
    platform: str,
    external_message_id: str = "",
    media_url: str = "",
    media_type: str = "",
    delivery_status: str = "sent",
    metadata: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    ts = now_ms()
    msg_id = f"msg_{ts}_{secrets.token_hex(3)}"
    msg = {
        "id": msg_id,
        "conversationId": conversation_id,
        "platform": platform,
        "direction": direction,
        "senderType": sender_type,
        "text": sanitize_text(text, 4000),
        "mediaUrl": sanitize_text(media_url, 1000),
        "mediaType": sanitize_text(media_type, 40),
        "externalMessageId": sanitize_text(external_message_id, 180),
        "deliveryStatus": delivery_status,
        "metadata": metadata or {},
        "timestamp": ts,
        "serverTimestamp": server_ts(db),
    }
    db.set(collection_path("messages", retailer_id, conversation_id, msg_id), msg)

    conv_path = collection_path("conversations", retailer_id, conversation_id)

    def _update_conv(cur: Any) -> Any:
        if not cur or not isinstance(cur, dict):
            return cur
        cur = dict(cur)
        preview = msg["text"] or (f"[{msg['mediaType'] or 'media'}]" if msg["mediaUrl"] else "")
        cur["lastMessage"] = preview[:200]
        cur["lastMessageDirection"] = direction
        cur["lastMessageAt"] = ts
        cur["updatedAt"] = ts
        if direction == "inbound":
            cur["unreadCount"] = int(cur.get("unreadCount", 0)) + 1
            cur["lastCustomerMessageAt"] = ts
            cust_id = cur.get("customerId")
            if cust_id:
                db.update(collection_path("customers", retailer_id, cust_id), {"lastMessageAt": ts, "updatedAt": ts})
        else:
            last_in = int(cur.get("lastCustomerMessageAt", 0) or 0)
            if last_in and ts >= last_in and (ts - last_in) < 86_400_000:
                times = list(cur.get("responseTimesMs") or [])
                times.append(ts - last_in)
                cur["responseTimesMs"] = times[-30:]
            if sender_type == "ai":
                cur["aiHandledCount"] = int(cur.get("aiHandledCount", 0)) + 1
            elif sender_type == "human":
                cur["humanHandledCount"] = int(cur.get("humanHandledCount", 0)) + 1
                cur["unreadCount"] = 0
                cur["needsHumanAttention"] = False
        return cur

    db.transaction(conv_path, _update_conv)
    return msg


def list_messages(db: Any, retailer_id: str, conversation_id: str, limit: int = 50) -> List[Dict[str, Any]]:
    raw = db.get(collection_path("messages", retailer_id, conversation_id)) or {}
    msgs = []
    for mid, mdata in raw.items():
        if isinstance(mdata, dict):
            m = dict(mdata)
            m.setdefault("id", mid)
            msgs.append(m)
    msgs.sort(key=lambda x: x.get("timestamp", 0))
    return msgs[-max(1, min(limit, 200)) :]


def update_conversation_state(db: Any, retailer_id: str, conversation_id: str, updates: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    path = collection_path("conversations", retailer_id, conversation_id)
    if not db.get(path):
        return None
    allowed: Dict[str, Any] = {"updatedAt": now_ms()}
    for key in ("aiEnabled", "humanTakeover", "needsHumanAttention"):
        if key in updates:
            allowed[key] = bool(updates[key])
    if "unreadCount" in updates:
        allowed["unreadCount"] = max(0, int(updates["unreadCount"]))
    if "status" in updates and updates["status"] in ("open", "resolved", "pending"):
        allowed["status"] = updates["status"]
    # When retailer takes over, automatically pause AI
    if allowed.get("humanTakeover") is True and "aiEnabled" not in allowed:
        allowed["aiEnabled"] = False
    db.update(path, allowed)
    return get_conversation(db, retailer_id, conversation_id)
