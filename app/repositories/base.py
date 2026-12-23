"""Shared repository constants, path helpers, timestamp helpers, and audit logging."""

from __future__ import annotations

import time
from typing import Any, Dict, Optional

ROOT = "retail_platform"


def now_ms() -> int:
    return int(time.time() * 1000)


def server_ts(db: Any) -> Any:
    return db.server_timestamp()


def to_float(value: Any, default: float = 0.0) -> float:
    try:
        num = float(value)
        if num != num:  # NaN check
            return default
        return num
    except (TypeError, ValueError):
        return default


def to_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def round_money(value: Any) -> float:
    return round(to_float(value, 0.0), 2)


def retailer_path(retailer_id: str, *parts: str) -> str:
    clean = [ROOT, "retailers", retailer_id] + [p.strip("/") for p in parts if p]
    return "/".join(clean)


def collection_path(collection: str, retailer_id: str, *parts: str) -> str:
    clean = [ROOT, collection, retailer_id] + [p.strip("/") for p in parts if p]
    return "/".join(clean)


def log_audit(
    db: Any,
    retailer_id: str,
    action: str,
    actor_uid: str = "system",
    target_type: str = "",
    target_id: str = "",
    metadata: Optional[Dict[str, Any]] = None,
) -> None:
    """Append an audit trail record scoped to the retailer."""
    entry = {
        "action": action,
        "actorUid": actor_uid,
        "targetType": target_type,
        "targetId": target_id,
        "metadata": metadata or {},
        "timestamp": now_ms(),
        "serverTimestamp": server_ts(db),
    }
    db.push(collection_path("audit_logs", retailer_id), entry)
