"""Retailer workspace, profile, knowledge, AI instructions, categories, and social accounts."""

from __future__ import annotations

import re
import secrets
from typing import Any, Dict, List, Optional

from app.repositories.base import ROOT, log_audit, now_ms, retailer_path, round_money, server_ts
from app.security import TokenCipher, mask_secret, sanitize_firebase_key, sanitize_text

SUPPORTED_PLATFORMS = ("whatsapp", "instagram", "facebook")

DEFAULT_AI_INSTRUCTIONS = (
    "You are a helpful, polite customer assistant for this retail store. "
    "Always reply in the customer's language (English, Nepali, or mixed Nepali-English). "
    "Use ONLY verified product details, prices, stock, and business policies returned by your tools. "
    "Never invent prices, discounts, stock availability, or tracking details. "
    "Before creating an order, collect product, variant/size/color if applicable, quantity, "
    "customer name, delivery address, and phone number, show a complete summary with server-calculated "
    "totals, and ask for explicit confirmation. If you are unsure, politely say you will connect a human staff member."
)

DEFAULT_AI_SETTINGS: Dict[str, Any] = {
    "enabled": True,
    "mode": "auto",  # "auto" | "manual"
    "channels": {
        "whatsapp": True,
        "instagram": True,
        "facebook": True,
    },
    "preferredLanguage": "auto",  # "auto" | "en" | "ne" | "mixed"
    "businessHoursOnly": False,
    "enableRecommendations": True,
    "enableOrderTaking": True,
    "enableCustomerSupport": True,
    "humanHandoffMessage": "I'm connecting you with our store team right now. Someone will reply shortly!",
}

DEFAULT_BUSINESS_KNOWLEDGE: Dict[str, Any] = {
    "businessName": "",
    "businessDescription": "",
    "location": "",
    "phone": "",
    "currency": "NPR",
    "openingHours": "Sun-Fri: 10:00 AM - 7:00 PM",
    "deliveryAreas": "",
    "defaultDeliveryCharge": 0.0,
    "freeDeliveryMinimum": 0.0,
    "deliveryEstimate": "",
    "paymentMethods": "Cash on Delivery, eSewa, Khalti, Fonepay",
    "returnPolicy": "",
    "exchangePolicy": "",
    "refundPolicy": "",
    "faqs": [],
    "specialOffers": "",
    "otherInfo": "",
}


def generate_retailer_id() -> str:
    return f"ret_{secrets.token_hex(6)}"


def slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return slug or f"cat-{secrets.token_hex(3)}"


def create_retailer_workspace(
    db: Any,
    owner_uid: str,
    email: str,
    business_name: str,
    phone: str = "",
    currency: str = "NPR",
    retailer_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Create an isolated workspace for a new retailer and bind owner_uid -> retailerId."""
    rid = retailer_id or generate_retailer_id()
    ts = now_ms()
    clean_name = sanitize_text(business_name, 140) or "My Store"
    clean_phone = sanitize_text(phone, 40)
    clean_currency = (sanitize_text(currency, 8) or "NPR").upper()

    profile = {
        "retailerId": rid,
        "ownerUid": owner_uid,
        "ownerEmail": sanitize_text(email, 180),
        "businessName": clean_name,
        "phone": clean_phone,
        "currency": clean_currency,
        "timezone": "Asia/Kathmandu",
        "logoUrl": "",
        "createdAt": ts,
        "updatedAt": ts,
    }
    knowledge = dict(DEFAULT_BUSINESS_KNOWLEDGE)
    knowledge["businessName"] = clean_name
    knowledge["phone"] = clean_phone
    knowledge["currency"] = clean_currency

    settings = {
        "currency": clean_currency,
        "lowStockDefaultThreshold": 5,
        "orderPrefix": "ORD",
        "orderCounter": 1000,
        "notifyOnStatusChange": True,
        "ai": dict(DEFAULT_AI_SETTINGS),
        "updatedAt": ts,
    }
    ai_instructions = {
        "text": DEFAULT_AI_INSTRUCTIONS,
        "updatedAt": ts,
        "updatedBy": owner_uid,
    }

    db.set(retailer_path(rid, "profile"), profile)
    db.set(retailer_path(rid, "business_knowledge"), knowledge)
    db.set(retailer_path(rid, "settings"), settings)
    db.set(retailer_path(rid, "ai_instructions"), ai_instructions)
    db.set(
        f"{ROOT}/user_retailers/{sanitize_firebase_key(owner_uid)}",
        {
            "retailerId": rid,
            "role": "owner",
            "email": sanitize_text(email, 180),
            "createdAt": ts,
        },
    )

    log_audit(db, rid, "workspace_created", actor_uid=owner_uid, target_type="retailer", target_id=rid)
    return profile


def get_retailer_profile(db: Any, retailer_id: str) -> Dict[str, Any]:
    return db.get(retailer_path(retailer_id, "profile")) or {"retailerId": retailer_id}


def update_retailer_profile(db: Any, retailer_id: str, data: Dict[str, Any], actor_uid: str) -> Dict[str, Any]:
    allowed = ("businessName", "phone", "currency", "timezone", "logoUrl", "ownerEmail")
    updates: Dict[str, Any] = {"updatedAt": now_ms()}
    for key in allowed:
        if key in data:
            val = sanitize_text(data[key], 300 if key == "logoUrl" else 140)
            if key == "currency" and val:
                val = val.upper()
            updates[key] = val
    db.update(retailer_path(retailer_id, "profile"), updates)
    # Keep knowledge businessName/currency/phone aligned if changed
    sync = {}
    for k in ("businessName", "phone", "currency"):
        if k in updates:
            sync[k] = updates[k]
    if sync:
        db.update(retailer_path(retailer_id, "business_knowledge"), sync)
    if "currency" in updates:
        db.update(retailer_path(retailer_id, "settings"), {"currency": updates["currency"]})
    log_audit(db, retailer_id, "profile_updated", actor_uid=actor_uid, target_type="profile", target_id=retailer_id)
    return get_retailer_profile(db, retailer_id)


def get_business_knowledge(db: Any, retailer_id: str) -> Dict[str, Any]:
    saved = db.get(retailer_path(retailer_id, "business_knowledge")) or {}
    merged = dict(DEFAULT_BUSINESS_KNOWLEDGE)
    merged.update(saved)
    if not isinstance(merged.get("faqs"), list):
        merged["faqs"] = []
    return merged


def update_business_knowledge(db: Any, retailer_id: str, data: Dict[str, Any], actor_uid: str) -> Dict[str, Any]:
    current = get_business_knowledge(db, retailer_id)
    text_fields = (
        "businessName",
        "businessDescription",
        "location",
        "phone",
        "currency",
        "openingHours",
        "deliveryAreas",
        "deliveryEstimate",
        "paymentMethods",
        "returnPolicy",
        "exchangePolicy",
        "refundPolicy",
        "specialOffers",
        "otherInfo",
    )
    for field in text_fields:
        if field in data:
            max_len = 2500 if field in ("businessDescription", "otherInfo", "returnPolicy", "exchangePolicy", "refundPolicy", "specialOffers") else 500
            val = sanitize_text(data[field], max_len)
            if field == "currency" and val:
                val = val.upper()
            current[field] = val

    if "defaultDeliveryCharge" in data:
        current["defaultDeliveryCharge"] = max(0.0, round_money(data["defaultDeliveryCharge"]))
    if "freeDeliveryMinimum" in data:
        current["freeDeliveryMinimum"] = max(0.0, round_money(data["freeDeliveryMinimum"]))

    if "faqs" in data and isinstance(data["faqs"], list):
        clean_faqs = []
        for item in data["faqs"][:50]:
            if isinstance(item, dict):
                q = sanitize_text(item.get("question"), 300)
                a = sanitize_text(item.get("answer"), 1200)
                if q and a:
                    clean_faqs.append({"question": q, "answer": a})
        current["faqs"] = clean_faqs

    current["updatedAt"] = now_ms()
    db.set(retailer_path(retailer_id, "business_knowledge"), current)
    log_audit(db, retailer_id, "knowledge_updated", actor_uid=actor_uid, target_type="knowledge", target_id=retailer_id)
    return current


def get_settings(db: Any, retailer_id: str) -> Dict[str, Any]:
    saved = db.get(retailer_path(retailer_id, "settings")) or {}
    ai = dict(DEFAULT_AI_SETTINGS)
    ai_saved = saved.get("ai") or {}
    ai.update({k: v for k, v in ai_saved.items() if k != "channels"})
    channels = dict(DEFAULT_AI_SETTINGS["channels"])
    if isinstance(ai_saved.get("channels"), dict):
        channels.update({k: bool(v) for k, v in ai_saved["channels"].items() if k in SUPPORTED_PLATFORMS})
    ai["channels"] = channels
    saved.setdefault("currency", "NPR")
    saved.setdefault("lowStockDefaultThreshold", 5)
    saved.setdefault("orderPrefix", "ORD")
    saved.setdefault("orderCounter", 1000)
    saved.setdefault("notifyOnStatusChange", True)
    saved["ai"] = ai
    return saved


def update_ai_settings(db: Any, retailer_id: str, data: Dict[str, Any], actor_uid: str) -> Dict[str, Any]:
    settings = get_settings(db, retailer_id)
    ai = settings["ai"]
    for bool_key in (
        "enabled",
        "businessHoursOnly",
        "enableRecommendations",
        "enableOrderTaking",
        "enableCustomerSupport",
    ):
        if bool_key in data:
            ai[bool_key] = bool(data[bool_key])
    if "mode" in data and data["mode"] in ("auto", "manual"):
        ai["mode"] = data["mode"]
    if "preferredLanguage" in data and data["preferredLanguage"] in ("auto", "en", "ne", "mixed"):
        ai["preferredLanguage"] = data["preferredLanguage"]
    if "humanHandoffMessage" in data:
        ai["humanHandoffMessage"] = sanitize_text(data["humanHandoffMessage"], 500)
    if isinstance(data.get("channels"), dict):
        for ch in SUPPORTED_PLATFORMS:
            if ch in data["channels"]:
                ai["channels"][ch] = bool(data["channels"][ch])

    if "notifyOnStatusChange" in data:
        settings["notifyOnStatusChange"] = bool(data["notifyOnStatusChange"])
    if "lowStockDefaultThreshold" in data:
        try:
            settings["lowStockDefaultThreshold"] = max(0, int(data["lowStockDefaultThreshold"]))
        except (TypeError, ValueError):
            pass

    settings["ai"] = ai
    settings["updatedAt"] = now_ms()
    db.set(retailer_path(retailer_id, "settings"), settings)
    log_audit(db, retailer_id, "ai_settings_updated", actor_uid=actor_uid, target_type="settings", target_id=retailer_id)
    return settings


def get_ai_instructions(db: Any, retailer_id: str) -> Dict[str, Any]:
    saved = db.get(retailer_path(retailer_id, "ai_instructions")) or {}
    return {
        "text": saved.get("text") if saved.get("text") is not None else DEFAULT_AI_INSTRUCTIONS,
        "updatedAt": saved.get("updatedAt"),
        "updatedBy": saved.get("updatedBy"),
    }


def update_ai_instructions(db: Any, retailer_id: str, text: str, actor_uid: str) -> Dict[str, Any]:
    payload = {
        "text": sanitize_text(text, 6000),
        "updatedAt": now_ms(),
        "updatedBy": actor_uid,
    }
    db.set(retailer_path(retailer_id, "ai_instructions"), payload)
    log_audit(db, retailer_id, "ai_instructions_updated", actor_uid=actor_uid, target_type="ai_instructions", target_id=retailer_id)
    return payload


# --- Categories ---

def list_categories(db: Any, retailer_id: str) -> List[Dict[str, Any]]:
    raw = db.get(retailer_path(retailer_id, "categories")) or {}
    items = []
    for cid, cat in raw.items():
        if isinstance(cat, dict):
            item = dict(cat)
            item["id"] = cid
            items.append(item)
    items.sort(key=lambda c: c.get("name", "").lower())
    return items


def save_category(db: Any, retailer_id: str, name: str, description: str = "", category_id: Optional[str] = None) -> Dict[str, Any]:
    clean_name = sanitize_text(name, 80)
    if not clean_name:
        raise ValueError("Category name is required.")
    cid = category_id or f"cat_{slugify(clean_name)}_{secrets.token_hex(2)}"
    payload = {
        "name": clean_name,
        "slug": slugify(clean_name),
        "description": sanitize_text(description, 300),
        "updatedAt": now_ms(),
    }
    if not category_id:
        payload["createdAt"] = payload["updatedAt"]
    db.update(retailer_path(retailer_id, "categories", cid), payload)
    result = dict(payload)
    result["id"] = cid
    return result


def delete_category(db: Any, retailer_id: str, category_id: str) -> bool:
    path = retailer_path(retailer_id, "categories", category_id)
    if not db.get(path):
        return False
    db.delete(path)
    return True


# --- Social Accounts (encrypted backend storage + safe public status mirror) ---

def save_social_account(
    db: Any,
    cipher: TokenCipher,
    retailer_id: str,
    platform: str,
    access_token: str,
    account_id: str,
    account_name: str = "",
    extra: Optional[Dict[str, Any]] = None,
    actor_uid: str = "system",
) -> Dict[str, Any]:
    if platform not in SUPPORTED_PLATFORMS:
        raise ValueError(f"Unsupported platform: {platform}")
    clean_account_id = sanitize_text(account_id, 128)
    if not clean_account_id:
        raise ValueError("Platform account ID (Phone Number ID / IG ID / Page ID) is required.")
    if not access_token:
        raise ValueError("Access token is required.")

    encrypted_token = cipher.encrypt(access_token.strip())
    ts = now_ms()
    extra_clean = {k: sanitize_text(v, 250) for k, v in (extra or {}).items() if v is not None}

    # Remove old lookup pointer if account_id changed
    existing = db.get(f"{ROOT}/social_accounts/{retailer_id}/{platform}")
    if existing and existing.get("accountId") and existing["accountId"] != clean_account_id:
        db.delete(f"{ROOT}/social_lookup/{platform}/{sanitize_firebase_key(existing['accountId'])}")

    record = {
        "platform": platform,
        "connected": True,
        "accountId": clean_account_id,
        "accountName": sanitize_text(account_name, 140),
        "encryptedAccessToken": encrypted_token,
        "tokenPreview": mask_secret(access_token.strip()),
        "connectionMethod": extra_clean.get("connectionMethod", "manual"),
        "businessAccountId": extra_clean.get("businessAccountId", ""),
        "pageId": extra_clean.get("pageId", ""),
        "username": extra_clean.get("username", ""),
        "displayPhoneNumber": extra_clean.get("displayPhoneNumber", ""),
        "lastError": "",
        "lastEventAt": existing.get("lastEventAt") if existing else None,
        "connectedAt": ts,
        "updatedAt": ts,
    }
    db.set(f"{ROOT}/social_accounts/{retailer_id}/{platform}", record)

    # Non-sensitive mirror readable by authenticated retailer frontend via Firebase rules
    public_status = _to_public_social_status(platform, record)
    db.set(f"{ROOT}/social_account_status/{retailer_id}/{platform}", public_status)

    # Lookup index for incoming webhooks (backend only)
    db.set(
        f"{ROOT}/social_lookup/{platform}/{sanitize_firebase_key(clean_account_id)}",
        {"retailerId": retailer_id, "updatedAt": ts},
    )

    log_audit(
        db,
        retailer_id,
        "social_account_connected",
        actor_uid=actor_uid,
        target_type="social_account",
        target_id=platform,
        metadata={"accountId": clean_account_id, "method": record["connectionMethod"]},
    )
    return public_status


def _to_public_social_status(platform: str, record: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not record or not record.get("connected"):
        return {
            "platform": platform,
            "connected": False,
            "accountId": "",
            "accountName": "",
            "tokenPreview": "",
            "connectionMethod": "",
            "displayPhoneNumber": "",
            "username": "",
            "lastError": (record or {}).get("lastError", ""),
            "lastEventAt": (record or {}).get("lastEventAt"),
            "connectedAt": None,
        }
    return {
        "platform": platform,
        "connected": True,
        "accountId": record.get("accountId", ""),
        "accountName": record.get("accountName", ""),
        "tokenPreview": record.get("tokenPreview", ""),
        "connectionMethod": record.get("connectionMethod", "manual"),
        "businessAccountId": record.get("businessAccountId", ""),
        "pageId": record.get("pageId", ""),
        "displayPhoneNumber": record.get("displayPhoneNumber", ""),
        "username": record.get("username", ""),
        "lastError": record.get("lastError", ""),
        "lastEventAt": record.get("lastEventAt"),
        "connectedAt": record.get("connectedAt"),
    }


def list_social_statuses(db: Any, retailer_id: str) -> Dict[str, Dict[str, Any]]:
    raw = db.get(f"{ROOT}/social_accounts/{retailer_id}") or {}
    return {p: _to_public_social_status(p, raw.get(p)) for p in SUPPORTED_PLATFORMS}


def get_social_credentials(db: Any, cipher: TokenCipher, retailer_id: str, platform: str) -> Optional[Dict[str, Any]]:
    """Return decrypted social credentials strictly for backend API calls."""
    record = db.get(f"{ROOT}/social_accounts/{retailer_id}/{platform}")
    if not record or not record.get("connected"):
        return None
    enc = record.get("encryptedAccessToken", "")
    token = cipher.decrypt(enc) if enc else ""
    result = dict(record)
    result["accessToken"] = token
    return result


def record_social_event(db: Any, retailer_id: str, platform: str, error: str = "") -> None:
    ts = now_ms()
    updates = {"lastEventAt": ts, "lastError": sanitize_text(error, 400), "updatedAt": ts}
    db.update(f"{ROOT}/social_accounts/{retailer_id}/{platform}", updates)
    db.update(f"{ROOT}/social_account_status/{retailer_id}/{platform}", {"lastEventAt": ts, "lastError": updates["lastError"]})


def disconnect_social_account(db: Any, retailer_id: str, platform: str, actor_uid: str) -> Dict[str, Any]:
    if platform not in SUPPORTED_PLATFORMS:
        raise ValueError(f"Unsupported platform: {platform}")
    existing = db.get(f"{ROOT}/social_accounts/{retailer_id}/{platform}")
    if existing and existing.get("accountId"):
        db.delete(f"{ROOT}/social_lookup/{platform}/{sanitize_firebase_key(existing['accountId'])}")
    db.delete(f"{ROOT}/social_accounts/{retailer_id}/{platform}")
    status = _to_public_social_status(platform, None)
    db.set(f"{ROOT}/social_account_status/{retailer_id}/{platform}", status)
    log_audit(db, retailer_id, "social_account_disconnected", actor_uid=actor_uid, target_type="social_account", target_id=platform)
    return status


def find_retailer_by_social_account(db: Any, platform: str, account_id: str) -> Optional[str]:
    if not account_id:
        return None
    entry = db.get(f"{ROOT}/social_lookup/{platform}/{sanitize_firebase_key(account_id)}")
    if isinstance(entry, dict) and entry.get("retailerId"):
        return str(entry["retailerId"])
    return None
