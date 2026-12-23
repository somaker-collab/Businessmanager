"""Flask application factory wiring Firebase, Gemini AI, Meta APIs, security headers, and routes."""

from __future__ import annotations

import logging
import os
from typing import Any, Optional

from flask import Flask, jsonify, request

from app.config import AppConfig
from app.extensions import init_backends
from app.security import InMemoryRateLimiter, TokenCipher
from app.services.gemini_service import GeminiAIService
from app.services.meta_service import MetaClient

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)


def create_app(
    config: Optional[AppConfig] = None,
    db_adapter: Any = None,
    auth_adapter: Any = None,
    storage_bucket: Any = None,
    ai_service: Optional[GeminiAIService] = None,
    meta_client: Optional[MetaClient] = None,
) -> Flask:
    cfg = config or AppConfig.from_env()
    static_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "static"))

    app = Flask(__name__, static_folder=static_dir, static_url_path="")
    app.config["SECRET_KEY"] = cfg.secret_key
    app.config["MAX_CONTENT_LENGTH"] = cfg.max_content_length
    app.config["APP_CONFIG"] = cfg
    app.config["TESTING"] = cfg.testing

    if db_adapter is None or auth_adapter is None:
        init_db, init_auth, init_bucket = init_backends(cfg)
        db_adapter = db_adapter or init_db
        auth_adapter = auth_adapter or init_auth
        storage_bucket = storage_bucket if storage_bucket is not None else init_bucket

    cipher = TokenCipher(
        raw_key=cfg.token_encryption_key,
        secret_fallback=cfg.secret_key,
        allow_fallback=not cfg.is_production,
    )

    app.extensions["db"] = db_adapter
    app.extensions["fb_auth"] = auth_adapter
    app.extensions["storage_bucket"] = storage_bucket
    app.extensions["token_cipher"] = cipher
    app.extensions["rate_limiter"] = InMemoryRateLimiter()
    app.extensions["ai_service"] = ai_service or GeminiAIService(cfg)
    app.extensions["meta_client"] = meta_client or MetaClient(cfg)

    # Register blueprints
    from app.routes.auth import auth_bp
    from app.routes.dashboard import dashboard_bp
    from app.routes.frontend import frontend_bp
    from app.routes.inbox import inbox_bp
    from app.routes.knowledge import knowledge_bp
    from app.routes.orders import orders_bp
    from app.routes.products import products_bp
    from app.routes.social import social_bp
    from app.routes.webhooks import webhooks_bp

    app.register_blueprint(auth_bp)
    app.register_blueprint(products_bp)
    app.register_blueprint(knowledge_bp)
    app.register_blueprint(orders_bp)
    app.register_blueprint(inbox_bp)
    app.register_blueprint(social_bp)
    app.register_blueprint(webhooks_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(frontend_bp)

    @app.after_request
    def apply_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if cfg.is_production:
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")

        origin = request.headers.get("Origin", "")
        if origin and (origin in cfg.cors_allowed_origins or "*" in cfg.cors_allowed_origins):
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type, X-Requested-With"
            response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, PATCH, DELETE, OPTIONS"
            response.headers.setdefault("Vary", "Origin")
        return response

    @app.route("/api/<path:_any>", methods=["OPTIONS"])
    def handle_preflight(_any: str):
        return ("", 204)

    @app.errorhandler(404)
    def handle_404(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Endpoint not found."}), 404
        return err

    @app.errorhandler(413)
    def handle_413(_err):
        return jsonify({"error": "Uploaded payload exceeds the maximum allowed size."}), 413

    @app.errorhandler(500)
    def handle_500(_err):
        return jsonify({"error": "An unexpected server error occurred."}), 500

    return app
