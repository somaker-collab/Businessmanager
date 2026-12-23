"""Customer order-status notifications with messaging-window checks and retry logging."""

from __future__ import annotations

import logging
from typing import Any, Dict

from app.repositories.base import now_ms
from app.repositories.conversations import append_message, get_conversation
from app.repositories.retailers import get_settings, get_social_credentials, record_social_event
from app.repositories.webhooks import log_notification
from app.security import TokenCipher
from app.services.meta_service import MetaAPIError, MetaClient

logger = logging.getLogger(__name__)

TWENTY_FOUR_HOURS_MS = 24 * 60 * 60 * 1000

STATUS_MESSAGES = {
    "accepted": "Your order {order_number} has been accepted! We will start preparing it shortly.",
    "processing": "Your order {order_number} is currently being prepared.",
    "ready_for_dispatch": "Your order {order_number} is packed and ready for dispatch.",
    "shipped": "Your order {order_number} has been shipped! We will update you when it is out for delivery.",
    "out_for_delivery": "Your order {order_number} is out for delivery.",
    "delivered": "Your order {order_number} has been delivered. Thank you for shopping with us!",
    "rejected": "Unfortunately, your order {order_number} was rejected. Reason: {reason}",
    "cancelled": "Your order {order_number} has been cancelled. {reason}",
}


def format_status_message(order_number: str, status: str, reason: str = "") -> str:
    template = STATUS_MESSAGES.get(status)
    if not template:
        return f"Your order {order_number} status has been updated to {status.replace('_', ' ').title()}."
    clean_reason = reason.strip() if reason else "Please contact the store for details."
    return template.format(order_number=order_number, reason=clean_reason).strip()


def send_order_status_notification(
    db: Any,
    cipher: TokenCipher,
    meta_client: MetaClient,
    retailer_id: str,
    order: Dict[str, Any],
    new_status: str,
    reason: str = "",
) -> Dict[str, Any]:
    """Send order status update through the original messaging channel where permitted."""
    settings = get_settings(db, retailer_id)
    if not settings.get("notifyOnStatusChange", True):
        return {"status": "skipped", "reason": "Notifications disabled by retailer settings."}

    platform = order.get("platform", "")
    recipient = order.get("externalCustomerId", "")
    order_number = order.get("orderNumber", order.get("id", ""))
    message = format_status_message(order_number, new_status, reason)

    if platform not in ("whatsapp", "instagram", "facebook") or not recipient:
        log_notification(
            db,
            retailer_id,
            order["id"],
            platform or "manual",
            recipient,
            message,
            status="skipped",
            error="No connected messaging channel identity on this order.",
        )
        return {"status": "skipped", "reason": "Manual order without messaging channel."}

    creds = get_social_credentials(db, cipher, retailer_id, platform)
    if not creds:
        entry = log_notification(
            db,
            retailer_id,
            order["id"],
            platform,
            recipient,
            message,
            status="failed",
            error=f"{platform.title()} account is not connected.",
        )
        return {"status": "failed", "error": entry["error"], "logId": entry["id"]}

    # Respect 24-hour customer service messaging window
    conv_id = order.get("conversationId", "")
    within_window = True
    if conv_id:
        conv = get_conversation(db, retailer_id, conv_id)
        if conv and conv.get("lastCustomerMessageAt"):
            elapsed = now_ms() - int(conv["lastCustomerMessageAt"])
            within_window = elapsed <= TWENTY_FOUR_HOURS_MS

    if not within_window and platform in ("whatsapp", "instagram"):
        err = (
            f"Outside {platform.title()} 24-hour messaging window. "
            "Use an approved message template to notify this customer."
        )
        entry = log_notification(
            db,
            retailer_id,
            order["id"],
            platform,
            recipient,
            message,
            status="failed",
            error=err,
        )
        return {"status": "failed", "error": err, "logId": entry["id"], "requiresTemplate": True}

    try:
        res = meta_client.send_text(platform, recipient, message, creds)
        ext_id = res.get("externalMessageId", "")
        record_social_event(db, retailer_id, platform)
        entry = log_notification(
            db,
            retailer_id,
            order["id"],
            platform,
            recipient,
            message,
            status="sent",
            external_message_id=ext_id,
        )
        if conv_id:
            append_message(
                db,
                retailer_id,
                conv_id,
                direction="outbound",
                sender_type="system",
                text=message,
                platform=platform,
                external_message_id=ext_id,
                metadata={"orderId": order["id"], "orderStatus": new_status},
            )
        return {"status": "sent", "externalMessageId": ext_id, "logId": entry["id"]}
    except MetaAPIError as exc:
        record_social_event(db, retailer_id, platform, error=exc.message)
        entry = log_notification(
            db,
            retailer_id,
            order["id"],
            platform,
            recipient,
            message,
            status="failed",
            error=exc.message,
        )
        return {"status": "failed", "error": exc.message, "logId": entry["id"]}
