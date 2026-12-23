"""Dashboard summary, real-data analytics, and audit log endpoints."""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from app.repositories.base import collection_path
from app.repositories.retailers import get_business_knowledge
from app.security import rate_limit, require_auth
from app.services.analytics_service import compute_analytics, compute_dashboard_summary

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/api")


@dashboard_bp.get("/dashboard/summary")
@require_auth()
@rate_limit()
def api_dashboard_summary():
    db = current_app.extensions["db"]
    summary = compute_dashboard_summary(db, g.retailer_id)
    knowledge = get_business_knowledge(db, g.retailer_id)
    summary["currency"] = knowledge.get("currency", "NPR")
    return jsonify(summary)


@dashboard_bp.get("/analytics")
@require_auth()
@rate_limit()
def api_analytics():
    db = current_app.extensions["db"]
    data = compute_analytics(
        db,
        g.retailer_id,
        date_from=request.args.get("from", ""),
        date_to=request.args.get("to", ""),
    )
    knowledge = get_business_knowledge(db, g.retailer_id)
    data["currency"] = knowledge.get("currency", "NPR")
    return jsonify(data)


@dashboard_bp.get("/audit-logs")
@require_auth(roles=("owner", "admin"))
def api_audit_logs():
    db = current_app.extensions["db"]
    raw = db.get(collection_path("audit_logs", g.retailer_id)) or {}
    items = []
    for aid, adata in raw.items():
        if isinstance(adata, dict):
            e = dict(adata)
            e["id"] = aid
            items.append(e)
    items.sort(key=lambda x: x.get("timestamp", 0), reverse=True)
    return jsonify({"logs": items[:100]})
