"""Incoming webhook parser, 15-step auto-reply pipeline, and persistent job queue processor."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from app.repositories.conversations import (
    append_message,
    get_conversation,
    get_or_create_conversation,
    list_messages,
    update_conversation_state,
    upsert_customer,
)
from app.repositories.retailers import (
    find_retailer_by_social_account,
    get_settings,
    get_social_credentials,
    record_social_event,
)
from app.repositories.webhooks import (
    claim_pending_jobs,
    claim_webhook_event,
    complete_job,
    enqueue_webhook_job,
    fail_job,
    mark_webhook_event,
)
from app.security import TokenCipher, sanitize_text
from app.services.gemini_service import GeminiAIService
from app.services.meta_service import MetaAPIError, MetaClient

logger = logging.getLogger(__name__)


def parse_meta_webhook_events(platform: str, payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Normalize incoming WhatsApp / Instagram / Facebook webhook payloads into event dicts."""
    events: List[Dict[str, Any]] = []
    if not isinstance(payload, dict):
        return events

    if platform == "whatsapp":
        for entry in payload.get("entry") or []:
            for change in entry.get("changes") or []:
                value = change.get("value") or {}
                metadata = value.get("metadata") or {}
                phone_number_id = str(metadata.get("phone_number_id") or "")
                contacts = {
                    str(c.get("wa_id", "")): (c.get("profile") or {}).get("name", "")
                    for c in (value.get("contacts") or [])
                }

                for msg in value.get("messages") or []:
                    msg_id = str(msg.get("id") or "")
                    sender = str(msg.get("from") or "")
                    mtype = msg.get("type", "text")
                    text = ""
                    media_url = ""
                    if mtype == "text":
                        text = (msg.get("text") or {}).get("body", "")
                    elif mtype == "interactive":
                        inter = msg.get("interactive") or {}
                        text = (
                            (inter.get("button_reply") or {}).get("title")
                            or (inter.get("list_reply") or {}).get("title")
                            or ""
                        )
                    elif mtype in ("image", "video", "audio", "document"):
                        obj = msg.get(mtype) or {}
                        text = obj.get("caption", "") or f"[{mtype} received]"
                        media_url = str(obj.get("id", ""))
                    elif mtype == "button":
                        text = (msg.get("button") or {}).get("text", "")
                    else:
                        text = f"[{mtype} message received]"

                    if msg_id and sender:
                        events.append(
                            {
                                "kind": "message",
                                "platform": "whatsapp",
                                "eventId": msg_id,
                                "accountId": phone_number_id,
                                "senderId": sender,
                                "senderName": contacts.get(sender, ""),
                                "text": sanitize_text(text, 4000),
                                "mediaType": mtype if mtype != "text" else "",
                                "mediaRef": media_url,
                                "timestamp": msg.get("timestamp"),
                            }
                        )

                for st in value.get("statuses") or []:
                    st_id = str(st.get("id") or "")
                    st_status = str(st.get("status") or "")
                    if st_id and st_status:
                        events.append(
                            {
                                "kind": "status",
                                "platform": "whatsapp",
                                "eventId": f"st_{st_id}_{st_status}",
                                "accountId": phone_number_id,
                                "messageId": st_id,
                                "status": st_status,
                                "errors": st.get("errors") or [],
                            }
                        )
        return events

    if platform in ("instagram", "facebook"):
        for entry in payload.get("entry") or []:
            account_id = str(entry.get("id") or "")
            for event in entry.get("messaging") or []:
                sender_id = str((event.get("sender") or {}).get("id") or "")
                recipient_id = str((event.get("recipient") or {}).get("id") or account_id)
                msg = event.get("message")
                if msg:
                    # Ignore echo messages sent by our own page/account
                    if msg.get("is_echo"):
                        continue
                    mid = str(msg.get("mid") or "")
                    text = msg.get("text", "")
                    media_type = ""
                    media_ref = ""
                    attachments = msg.get("attachments") or []
                    if attachments and isinstance(attachments, list):
                        first = attachments[0] or {}
                        media_type = str(first.get("type") or "")
                        media_ref = str((first.get("payload") or {}).get("url") or "")
                        if not text:
                            text = f"[{media_type or 'media'} received]"
                    if mid and sender_id:
                        events.append(
                            {
                                "kind": "message",
                                "platform": platform,
                                "eventId": mid,
                                "accountId": recipient_id,
                                "senderId": sender_id,
                                "senderName": "",
                                "text": sanitize_text(text, 4000),
                                "mediaType": media_type,
                                "mediaRef": media_ref,
                                "timestamp": event.get("timestamp"),
                            }
                        )
                elif event.get("delivery"):
                    mids = (event["delivery"].get("mids") or [])
                    if mids:
                        events.append(
                            {
                                "kind": "status",
                                "platform": platform,
                                "eventId": f"dlv_{mids[0]}",
                                "accountId": recipient_id,
                                "messageId": str(mids[0]),
                                "status": "delivered",
                            }
                        )
                elif event.get("read"):
                    wm = str(event["read"].get("watermark") or "")
                    if wm:
                        events.append(
                            {
                                "kind": "status",
                                "platform": platform,
                                "eventId": f"read_{sender_id}_{wm}",
                                "accountId": recipient_id,
                                "status": "read",
                            }
                        )
        return events

    return events


def ingest_webhook_payload(
    db: Any,
    platform: str,
    payload: Dict[str, Any],
    process_inline: bool = False,
    processor_deps: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Validate idempotency and enqueue incoming Meta events into persistent webhook_jobs."""
    events = parse_meta_webhook_events(platform, payload)
    accepted = 0
    duplicates = 0
    unmatched = 0
    job_ids: List[str] = []

    for ev in events:
        retailer_id = find_retailer_by_social_account(db, platform, ev.get("accountId", ""))
        if not retailer_id:
            unmatched += 1
            logger.warning(
                "Unmatched %s webhook account_id=%s (no connected retailer)",
                platform,
                ev.get("accountId"),
            )
            continue

        is_new = claim_webhook_event(db, platform, ev["eventId"], retailer_id=retailer_id)
        if not is_new:
            duplicates += 1
            continue

        ev["retailerId"] = retailer_id
        job_id = enqueue_webhook_job(db, "meta_event", ev, event_key=f"{platform}:{ev['eventId']}")
        job_ids.append(job_id)
        accepted += 1

    processed_inline = None
    if process_inline and processor_deps and job_ids:
        processed_inline = process_pending_jobs(
            db=db,
            cipher=processor_deps["cipher"],
            ai_service=processor_deps["ai_service"],
            meta_client=processor_deps["meta_client"],
            limit=max(len(job_ids), 5),
            max_attempts=processor_deps.get("max_attempts", 5),
        )

    return {
        "accepted": accepted,
        "duplicates": duplicates,
        "unmatched": unmatched,
        "jobIds": job_ids,
        "processedInline": processed_inline,
    }


def process_single_meta_event(
    db: Any,
    cipher: TokenCipher,
    ai_service: GeminiAIService,
    meta_client: MetaClient,
    event: Dict[str, Any],
) -> Dict[str, Any]:
    """Execute the full automatic AI reply workflow for one verified inbound event."""
    retailer_id = event["retailerId"]
    platform = event["platform"]
    event_id = event["eventId"]

    if event.get("kind") == "status":
        record_social_event(db, retailer_id, platform)
        mark_webhook_event(db, platform, event_id, "processed")
        return {"status": "status_recorded"}

    sender_id = event["senderId"]
    text = event.get("text", "")
    sender_name = event.get("senderName", "")

    # Steps 1-5: Identify customer, conversation, and save incoming message
    settings = get_settings(db, retailer_id)
    ai_cfg = settings.get("ai") or {}
    channel_ai_enabled = bool(ai_cfg.get("enabled", True)) and bool(
        (ai_cfg.get("channels") or {}).get(platform, True)
    ) and ai_cfg.get("mode", "auto") == "auto"

    customer = upsert_customer(
        db,
        retailer_id,
        platform=platform,
        external_id=sender_id,
        name=sender_name,
        phone=sender_id if platform == "whatsapp" else "",
    )
    conversation = get_or_create_conversation(
        db,
        retailer_id,
        platform=platform,
        external_id=sender_id,
        customer=customer,
        default_ai_enabled=channel_ai_enabled,
    )
    record_social_event(db, retailer_id, platform)

    append_message(
        db,
        retailer_id,
        conversation["id"],
        direction="inbound",
        sender_type="customer",
        text=text,
        platform=platform,
        external_message_id=event_id,
        media_url=event.get("mediaRef", ""),
        media_type=event.get("mediaType", ""),
        delivery_status="received",
    )

    # Check if AI is allowed to reply for this retailer AND conversation
    refreshed_conv = get_conversation(db, retailer_id, conversation["id"]) or conversation
    if not channel_ai_enabled or not refreshed_conv.get("aiEnabled", True) or refreshed_conv.get("humanTakeover", False):
        mark_webhook_event(db, platform, event_id, "processed_no_ai")
        return {"status": "saved_ai_paused", "conversationId": conversation["id"]}

    # Steps 6-12: Retrieve history and call centralized Gemini AI engine
    history = list_messages(db, retailer_id, conversation["id"], limit=16)
    ai_result = ai_service.generate_reply(
        db=db,
        retailer_id=retailer_id,
        customer_message=text,
        conversation_history=history,
        customer_id=customer["id"],
        external_customer_id=sender_id,
        platform=platform,
        conversation_id=conversation["id"],
    )
    reply_text = (ai_result.get("reply") or "").strip()
    if not reply_text:
        mark_webhook_event(db, platform, event_id, "processed_empty_reply")
        return {"status": "empty_reply"}

    # Step 13: Send through the retailer's own connected social account
    creds = get_social_credentials(db, cipher, retailer_id, platform)
    ext_reply_id = ""
    delivery_status = "sent"
    if creds:
        try:
            send_res = meta_client.send_text(platform, sender_id, reply_text, creds)
            ext_reply_id = send_res.get("externalMessageId", "")
            record_social_event(db, retailer_id, platform)
        except MetaAPIError as exc:
            delivery_status = "failed"
            record_social_event(db, retailer_id, platform, error=exc.message)
            logger.error("Outbound Meta send failed (%s/%s): %s", retailer_id, platform, exc.message)
            raise
    else:
        delivery_status = "failed"
        logger.warning("Retailer %s has no connected credentials for %s", retailer_id, platform)

    # Steps 14-15: Save outgoing reply and update conversation state
    append_message(
        db,
        retailer_id,
        conversation["id"],
        direction="outbound",
        sender_type="ai",
        text=reply_text,
        platform=platform,
        external_message_id=ext_reply_id,
        delivery_status=delivery_status,
        metadata={"model": ai_result.get("model", ""), "toolsUsed": [t["name"] for t in ai_result.get("toolCalls") or []]},
    )

    if ai_result.get("handoffTriggered"):
        update_conversation_state(
            db,
            retailer_id,
            conversation["id"],
            {"needsHumanAttention": True, "humanTakeover": True, "aiEnabled": False},
        )

    mark_webhook_event(db, platform, event_id, "processed")
    return {
        "status": "replied",
        "conversationId": conversation["id"],
        "externalMessageId": ext_reply_id,
        "toolsUsed": [t["name"] for t in ai_result.get("toolCalls") or []],
    }


def process_pending_jobs(
    db: Any,
    cipher: TokenCipher,
    ai_service: GeminiAIService,
    meta_client: MetaClient,
    limit: int = 15,
    max_attempts: int = 5,
) -> Dict[str, int]:
    """Claim and process due jobs from the persistent webhook_jobs queue."""
    jobs = claim_pending_jobs(db, limit=limit)
    stats = {"claimed": len(jobs), "done": 0, "failed": 0}
    for job in jobs:
        jid = job["id"]
        attempts = int(job.get("attempts", 1))
        try:
            if job.get("type") == "meta_event":
                process_single_meta_event(db, cipher, ai_service, meta_client, job.get("payload") or {})
            complete_job(db, jid)
            stats["done"] += 1
        except Exception as exc:
            logger.exception("Webhook job %s failed (attempt %d): %s", jid, attempts, exc)
            fail_job(db, jid, str(exc), attempts=attempts, max_attempts=max_attempts)
            payload = job.get("payload") or {}
            if payload.get("platform") and payload.get("eventId"):
                mark_webhook_event(db, payload["platform"], payload["eventId"], "retry_or_failed", error=str(exc))
            stats["failed"] += 1
    return stats
