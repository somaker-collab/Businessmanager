"""Webhook idempotency tracking, persistent job queue, and notification logs."""

from __future__ import annotations

import hashlib
import secrets
from typing import Any, Dict, List, Optional

from app.repositories.base import ROOT, collection_path, now_ms, server_ts
from app.security import sanitize_firebase_key, sanitize_text


def webhook_event_hash(platform: str, external_event_id: str) -> str:
    raw = f"{platform}:{external_event_id}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:48]


def claim_webhook_event(db: Any, platform: str, external_event_id: str, retailer_id: str = "") -> bool:
    """Atomically claim a webhook event ID to guarantee idempotency.

    Returns True if this is the first time seeing the event, False if duplicate.
    """
    ev_hash = webhook_event_hash(platform, external_event_id)
    path = f"{ROOT}/webhook_events/{ev_hash}"
    claimed = {"ok": False}

    def _claim(current: Any) -> Any:
        if current is not None:
            claimed["ok"] = False
            return current
        claimed["ok"] = True
        return {
            "platform": platform,
            "externalEventId": sanitize_text(external_event_id, 180),
            "retailerId": retailer_id,
            "status": "received",
            "receivedAt": now_ms(),
            "serverTimestamp": server_ts(db),
        }

    db.transaction(path, _claim)
    return claimed["ok"]


def mark_webhook_event(db: Any, platform: str, external_event_id: str, status: str, error: str = "") -> None:
    ev_hash = webhook_event_hash(platform, external_event_id)
    db.update(
        f"{ROOT}/webhook_events/{ev_hash}",
        {"status": status, "error": sanitize_text(error, 400), "updatedAt": now_ms()},
    )


def enqueue_webhook_job(db: Any, job_type: str, payload: Dict[str, Any], event_key: str = "") -> str:
    ts = now_ms()
    job_id = f"job_{ts}_{secrets.token_hex(4)}"
    record = {
        "id": job_id,
        "type": job_type,
        "eventKey": sanitize_text(event_key, 120),
        "payload": payload,
        "status": "pending",
        "attempts": 0,
        "lastError": "",
        "nextAttemptAt": ts,
        "createdAt": ts,
        "updatedAt": ts,
    }
    db.set(f"{ROOT}/webhook_jobs/{job_id}", record)
    return job_id


def claim_pending_jobs(db: Any, limit: int = 15) -> List[Dict[str, Any]]:
    raw = db.get(f"{ROOT}/webhook_jobs") or {}
    now = now_ms()
    candidates = []
    for jid, jdata in raw.items():
        if not isinstance(jdata, dict):
            continue
        status = jdata.get("status")
        next_at = int(jdata.get("nextAttemptAt", 0) or 0)
        if status in ("pending", "retry") and next_at <= now:
            candidates.append((next_at, jid))
    candidates.sort(key=lambda x: x[0])

    claimed: List[Dict[str, Any]] = []
    for _, jid in candidates[:limit]:
        path = f"{ROOT}/webhook_jobs/{jid}"
        won = {"ok": False}

        def _lock(cur: Any) -> Any:
            if not cur or cur.get("status") not in ("pending", "retry"):
                won["ok"] = False
                return cur
            if int(cur.get("nextAttemptAt", 0) or 0) > now_ms():
                won["ok"] = False
                return cur
            won["ok"] = True
            nxt = dict(cur)
            nxt["status"] = "processing"
            nxt["attempts"] = int(cur.get("attempts", 0)) + 1
            nxt["lockedAt"] = now_ms()
            nxt["updatedAt"] = now_ms()
            return nxt

        job = db.transaction(path, _lock)
        if won["ok"] and job:
            claimed.append(job)
    return claimed


def complete_job(db: Any, job_id: str) -> None:
    db.update(
        f"{ROOT}/webhook_jobs/{sanitize_firebase_key(job_id)}",
        {"status": "done", "completedAt": now_ms(), "updatedAt": now_ms()},
    )


def fail_job(db: Any, job_id: str, error: str, attempts: int, max_attempts: int = 5) -> None:
    ts = now_ms()
    if attempts >= max_attempts:
        status = "dead"
        next_at = ts
    else:
        status = "retry"
        backoff_ms = min(300_000, (2 ** attempts) * 5_000)
        next_at = ts + backoff_ms
    db.update(
        f"{ROOT}/webhook_jobs/{sanitize_firebase_key(job_id)}",
        {
            "status": status,
            "lastError": sanitize_text(error, 500),
            "nextAttemptAt": next_at,
            "updatedAt": ts,
        },
    )


def log_notification(
    db: Any,
    retailer_id: str,
    order_id: str,
    platform: str,
    recipient: str,
    message: str,
    status: str,
    event_type: str = "order_status",
    error: str = "",
    external_message_id: str = "",
    attempts: int = 1,
) -> Dict[str, Any]:
    ts = now_ms()
    nid = f"ntf_{ts}_{secrets.token_hex(3)}"
    entry = {
        "id": nid,
        "orderId": order_id,
        "platform": platform,
        "recipient": sanitize_text(recipient, 140),
        "eventType": event_type,
        "message": sanitize_text(message, 1500),
        "status": status,  # "sent" | "failed" | "skipped"
        "error": sanitize_text(error, 500),
        "externalMessageId": sanitize_text(external_message_id, 180),
        "attempts": attempts,
        "createdAt": ts,
        "serverTimestamp": server_ts(db),
    }
    db.set(collection_path("notification_logs", retailer_id, nid), entry)
    return entry


def list_notification_logs(db: Any, retailer_id: str, order_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
    raw = db.get(collection_path("notification_logs", retailer_id)) or {}
    items = []
    for nid, ndata in raw.items():
        if not isinstance(ndata, dict):
            continue
        if order_id and ndata.get("orderId") != order_id:
            continue
        item = dict(ndata)
        item.setdefault("id", nid)
        items.append(item)
    items.sort(key=lambda x: x.get("createdAt", 0), reverse=True)
    return items[:limit]
