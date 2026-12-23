"""Social account connections (manual credentials + official Meta OAuth) and status."""

from __future__ import annotations

import secrets
import time

from flask import Blueprint, current_app, g, jsonify, redirect, request

from app.repositories.base import ROOT
from app.repositories.retailers import (
    SUPPORTED_PLATFORMS,
    disconnect_social_account,
    list_social_statuses,
    save_social_account,
)
from app.security import rate_limit, require_auth, sanitize_firebase_key
from app.services.meta_service import MetaAPIError

social_bp = Blueprint("social", __name__, url_prefix="/api/social")


@social_bp.get("/accounts")
@require_auth()
def api_social_statuses():
    db = current_app.extensions["db"]
    cfg = current_app.config["APP_CONFIG"]
    base = cfg.app_base_url.rstrip("/")
    return jsonify(
        {
            "accounts": list_social_statuses(db, g.retailer_id),
            "oauthConfigured": bool(cfg.meta_app_id and cfg.meta_app_secret),
            "webhookUrls": {
                "whatsapp": f"{base}/api/webhooks/whatsapp",
                "instagram": f"{base}/api/webhooks/instagram",
                "facebook": f"{base}/api/webhooks/facebook",
            },
        }
    )


@social_bp.post("/accounts/<platform>/connect")
@require_auth()
@rate_limit()
def api_connect_manual(platform: str):
    if platform not in SUPPORTED_PLATFORMS:
        return jsonify({"error": f"Unsupported platform: {platform}"}), 400
    db = current_app.extensions["db"]
    cipher = current_app.extensions["token_cipher"]
    body = request.get_json(silent=True) or {}

    try:
        status = save_social_account(
            db=db,
            cipher=cipher,
            retailer_id=g.retailer_id,
            platform=platform,
            access_token=body.get("accessToken", ""),
            account_id=body.get("accountId", ""),
            account_name=body.get("accountName", ""),
            extra={
                "connectionMethod": "manual",
                "businessAccountId": body.get("businessAccountId", ""),
                "pageId": body.get("pageId", ""),
                "username": body.get("username", ""),
                "displayPhoneNumber": body.get("displayPhoneNumber", ""),
            },
            actor_uid=g.user_uid,
        )
    except (ValueError, RuntimeError) as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"account": status}), 201


@social_bp.delete("/accounts/<platform>")
@require_auth()
def api_disconnect(platform: str):
    if platform not in SUPPORTED_PLATFORMS:
        return jsonify({"error": f"Unsupported platform: {platform}"}), 400
    db = current_app.extensions["db"]
    status = disconnect_social_account(db, g.retailer_id, platform, actor_uid=g.user_uid)
    return jsonify({"account": status})


@social_bp.get("/oauth/start")
@require_auth()
def api_oauth_start():
    db = current_app.extensions["db"]
    meta_client = current_app.extensions["meta_client"]
    state = secrets.token_urlsafe(24)
    try:
        url, state = meta_client.build_oauth_url(state=state)
    except MetaAPIError as exc:
        return jsonify({"error": exc.message}), exc.status_code

    db.set(
        f"{ROOT}/oauth_states/{sanitize_firebase_key(state)}",
        {
            "retailerId": g.retailer_id,
            "uid": g.user_uid,
            "createdAt": int(time.time() * 1000),
            "expiresAt": int(time.time() * 1000) + 15 * 60 * 1000,
        },
    )
    return jsonify({"url": url, "state": state})


@social_bp.get("/oauth/callback")
def api_oauth_callback():
    db = current_app.extensions["db"]
    cipher = current_app.extensions["token_cipher"]
    meta_client = current_app.extensions["meta_client"]

    err = request.args.get("error")
    if err:
        return redirect(f"/#settings?social_error={err}")

    code = request.args.get("code", "")
    state = request.args.get("state", "")
    if not code or not state:
        return jsonify({"error": "Missing OAuth code or state."}), 400

    state_path = f"{ROOT}/oauth_states/{sanitize_firebase_key(state)}"
    saved = db.get(state_path)
    db.delete(state_path)
    if not saved or int(saved.get("expiresAt", 0)) < int(time.time() * 1000):
        return jsonify({"error": "Invalid or expired OAuth state."}), 400

    retailer_id = saved["retailerId"]
    uid = saved["uid"]
    try:
        token_data = meta_client.exchange_code_for_token(code)
        pages = meta_client.fetch_connected_pages(token_data["access_token"])
        for page in pages[:1]:
            if page.get("id") and page.get("access_token"):
                save_social_account(
                    db,
                    cipher,
                    retailer_id,
                    "facebook",
                    access_token=page["access_token"],
                    account_id=str(page["id"]),
                    account_name=page.get("name", ""),
                    extra={"connectionMethod": "oauth", "pageId": str(page["id"])},
                    actor_uid=uid,
                )
            ig = page.get("instagram_business_account") or {}
            if ig.get("id") and page.get("access_token"):
                save_social_account(
                    db,
                    cipher,
                    retailer_id,
                    "instagram",
                    access_token=page["access_token"],
                    account_id=str(ig["id"]),
                    account_name=ig.get("username", page.get("name", "")),
                    extra={"connectionMethod": "oauth", "username": ig.get("username", ""), "pageId": str(page["id"])},
                    actor_uid=uid,
                )
    except (MetaAPIError, RuntimeError, ValueError) as exc:
        return redirect(f"/#settings?social_error={str(exc)[:100]}")

    return redirect("/#settings?social_connected=1")
