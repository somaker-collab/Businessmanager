"""Public health/config endpoints and mobile-first SPA static serving."""

from __future__ import annotations

import os

from flask import Blueprint, current_app, jsonify, send_from_directory

frontend_bp = Blueprint("frontend", __name__)


@frontend_bp.get("/api/health")
def api_health():
    cfg = current_app.config["APP_CONFIG"]
    db = current_app.extensions["db"]
    return jsonify(
        {
            "ok": True,
            "service": "retailflow-business-manager",
            "environment": cfg.flask_env,
            "dataBackend": "memory" if getattr(db, "is_memory", False) else "firebase",
            "aiConfigured": bool(cfg.gemini_api_key),
        }
    )


@frontend_bp.get("/api/config/public")
def api_public_config():
    cfg = current_app.config["APP_CONFIG"]
    return jsonify(cfg.to_public_config())


@frontend_bp.get("/")
def serve_index():
    return send_from_directory(current_app.static_folder, "index.html")


@frontend_bp.get("/<path:path>")
def serve_static_or_spa(path: str):
    if path.startswith("api/"):
        return jsonify({"error": "Endpoint not found."}), 404
    full = os.path.join(current_app.static_folder or "", path)
    if full and os.path.isfile(full):
        return send_from_directory(current_app.static_folder, path)
    return send_from_directory(current_app.static_folder, "index.html")
