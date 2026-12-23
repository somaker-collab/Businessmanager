"""Business profile, knowledge base, AI settings, AI instructions, and live AI tester."""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from app.repositories.retailers import (
    get_ai_instructions,
    get_business_knowledge,
    get_retailer_profile,
    get_settings,
    update_ai_instructions,
    update_ai_settings,
    update_business_knowledge,
    update_retailer_profile,
)
from app.security import rate_limit, require_auth, sanitize_text

knowledge_bp = Blueprint("knowledge", __name__, url_prefix="/api")


@knowledge_bp.get("/profile")
@require_auth()
def api_get_profile():
    db = current_app.extensions["db"]
    return jsonify({"profile": get_retailer_profile(db, g.retailer_id)})


@knowledge_bp.put("/profile")
@knowledge_bp.patch("/profile")
@require_auth()
def api_update_profile():
    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    return jsonify({"profile": update_retailer_profile(db, g.retailer_id, body, actor_uid=g.user_uid)})


@knowledge_bp.get("/business-knowledge")
@require_auth()
def api_get_knowledge():
    db = current_app.extensions["db"]
    return jsonify({"knowledge": get_business_knowledge(db, g.retailer_id)})


@knowledge_bp.put("/business-knowledge")
@knowledge_bp.patch("/business-knowledge")
@require_auth()
def api_update_knowledge():
    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    return jsonify({"knowledge": update_business_knowledge(db, g.retailer_id, body, actor_uid=g.user_uid)})


@knowledge_bp.get("/ai-settings")
@require_auth()
def api_get_ai_settings():
    db = current_app.extensions["db"]
    cfg = current_app.config["APP_CONFIG"]
    settings = get_settings(db, g.retailer_id)
    return jsonify(
        {
            "settings": settings,
            "ai": settings.get("ai", {}),
            "platformAiConfigured": bool(cfg.gemini_api_key),
            "model": cfg.gemini_model,
        }
    )


@knowledge_bp.put("/ai-settings")
@knowledge_bp.patch("/ai-settings")
@require_auth()
def api_update_ai_settings():
    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    settings = update_ai_settings(db, g.retailer_id, body, actor_uid=g.user_uid)
    return jsonify({"settings": settings, "ai": settings.get("ai", {})})


@knowledge_bp.get("/ai-instructions")
@require_auth()
def api_get_ai_instructions():
    db = current_app.extensions["db"]
    return jsonify({"instructions": get_ai_instructions(db, g.retailer_id)})


@knowledge_bp.put("/ai-instructions")
@knowledge_bp.patch("/ai-instructions")
@require_auth()
def api_update_ai_instructions():
    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    text = body.get("text", "")
    return jsonify({"instructions": update_ai_instructions(db, g.retailer_id, text, actor_uid=g.user_uid)})


@knowledge_bp.post("/ai/test")
@require_auth()
@rate_limit(scope="ai_test")
def api_test_ai():
    """Sandbox endpoint letting retailers test Gemini replies against live store data."""
    db = current_app.extensions["db"]
    ai_service = current_app.extensions["ai_service"]
    body = request.get_json(silent=True) or {}
    message = sanitize_text(body.get("message"), 2000)
    history = body.get("history") if isinstance(body.get("history"), list) else []
    if not message:
        return jsonify({"error": "Message text is required."}), 400

    result = ai_service.generate_reply(
        db=db,
        retailer_id=g.retailer_id,
        customer_message=message,
        conversation_history=history,
        customer_id=f"sandbox_{g.user_uid}",
        external_customer_id=f"sandbox_{g.user_uid}",
        platform="sandbox",
        conversation_id="",
    )
    return jsonify(result)
