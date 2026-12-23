"""Official Meta webhook endpoints (WhatsApp, Instagram, Facebook) and durable job processor."""

from __future__ import annotations

from flask import Blueprint, Response, current_app, jsonify, request

from app.security import (
    constant_time_equals,
    rate_limit,
    require_cron_secret,
    verify_meta_signature,
)
from app.services.message_pipeline import ingest_webhook_payload, process_pending_jobs

webhooks_bp = Blueprint("webhooks", __name__, url_prefix="/api")


def _handle_verify():
    cfg = current_app.config["APP_CONFIG"]
    mode = request.args.get("hub.mode", "")
    token = request.args.get("hub.verify_token", "")
    challenge = request.args.get("hub.challenge", "")

    if mode == "subscribe" and constant_time_equals(token, cfg.meta_verify_token):
        return Response(challenge, status=200, mimetype="text/plain")
    return Response("Verification failed", status=403, mimetype="text/plain")


def _handle_event(platform: str):
    cfg = current_app.config["APP_CONFIG"]
    db = current_app.extensions["db"]
    raw_body = request.get_data(cache=True)

    # Signature validation is mandatory whenever META_APP_SECRET is set or in production
    sig_header = request.headers.get("X-Hub-Signature-256")
    if cfg.meta_app_secret or cfg.is_production:
        if not verify_meta_signature(raw_body, sig_header, cfg.meta_app_secret):
            return jsonify({"error": "Invalid webhook signature."}), 403

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON payload."}), 400

    deps = {
        "cipher": current_app.extensions["token_cipher"],
        "ai_service": current_app.extensions["ai_service"],
        "meta_client": current_app.extensions["meta_client"],
        "max_attempts": cfg.job_max_attempts,
    }
    summary = ingest_webhook_payload(
        db=db,
        platform=platform,
        payload=payload,
        process_inline=cfg.process_webhooks_inline,
        processor_deps=deps,
    )
    return jsonify({"ok": True, **summary}), 200


@webhooks_bp.get("/webhooks/whatsapp")
def whatsapp_verify():
    return _handle_verify()


@webhooks_bp.post("/webhooks/whatsapp")
@rate_limit("webhook_rate_limit_per_minute", scope="wh_whatsapp")
def whatsapp_webhook():
    return _handle_event("whatsapp")


@webhooks_bp.get("/webhooks/instagram")
def instagram_verify():
    return _handle_verify()


@webhooks_bp.post("/webhooks/instagram")
@rate_limit("webhook_rate_limit_per_minute", scope="wh_instagram")
def instagram_webhook():
    return _handle_event("instagram")


@webhooks_bp.get("/webhooks/facebook")
def facebook_verify():
    return _handle_verify()


@webhooks_bp.post("/webhooks/facebook")
@rate_limit("webhook_rate_limit_per_minute", scope="wh_facebook")
def facebook_webhook():
    return _handle_event("facebook")


@webhooks_bp.post("/internal/process-jobs")
@webhooks_bp.get("/internal/process-jobs")
@require_cron_secret
def api_process_jobs():
    """Drain persistent webhook_jobs queue (called by scheduler, external worker, or cron)."""
    cfg = current_app.config["APP_CONFIG"]
    stats = process_pending_jobs(
        db=current_app.extensions["db"],
        cipher=current_app.extensions["token_cipher"],
        ai_service=current_app.extensions["ai_service"],
        meta_client=current_app.extensions["meta_client"],
        limit=cfg.job_batch_size,
        max_attempts=cfg.job_max_attempts,
    )
    return jsonify({"ok": True, **stats})
