"""Product catalog, category management, and product image upload endpoints."""

from __future__ import annotations

from flask import Blueprint, current_app, g, jsonify, request

from app.repositories.products import (
    archive_or_delete_product,
    create_product,
    get_product,
    list_products,
    update_product,
)
from app.repositories.retailers import delete_category, list_categories, save_category
from app.security import rate_limit, require_auth
from app.services.storage_service import upload_product_image

products_bp = Blueprint("products", __name__, url_prefix="/api")


@products_bp.get("/products")
@require_auth()
@rate_limit()
def api_list_products():
    db = current_app.extensions["db"]
    items = list_products(
        db,
        g.retailer_id,
        query=request.args.get("q", ""),
        category=request.args.get("category", ""),
        status=request.args.get("status", "active"),
        available_only=request.args.get("available") == "true",
        low_stock_only=request.args.get("lowStock") == "true",
        limit=int(request.args.get("limit", 200) or 200),
    )
    return jsonify({"products": items, "count": len(items)})


@products_bp.post("/products")
@require_auth()
@rate_limit()
def api_create_product():
    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    try:
        product = create_product(db, g.retailer_id, body, actor_uid=g.user_uid)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"product": product}), 201


@products_bp.get("/products/<product_id>")
@require_auth()
@rate_limit()
def api_get_product(product_id: str):
    db = current_app.extensions["db"]
    product = get_product(db, g.retailer_id, product_id)
    if not product:
        return jsonify({"error": "Product not found."}), 404
    return jsonify({"product": product})


@products_bp.put("/products/<product_id>")
@products_bp.patch("/products/<product_id>")
@require_auth()
@rate_limit()
def api_update_product(product_id: str):
    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    try:
        product = update_product(db, g.retailer_id, product_id, body, actor_uid=g.user_uid)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    if not product:
        return jsonify({"error": "Product not found."}), 404
    return jsonify({"product": product})


@products_bp.delete("/products/<product_id>")
@require_auth()
@rate_limit()
def api_delete_product(product_id: str):
    db = current_app.extensions["db"]
    hard = request.args.get("hard") == "true"
    ok = archive_or_delete_product(db, g.retailer_id, product_id, hard_delete=hard, actor_uid=g.user_uid)
    if not ok:
        return jsonify({"error": "Product not found."}), 404
    return jsonify({"ok": True, "action": "deleted" if hard else "archived"})


@products_bp.post("/products/<product_id>/images")
@require_auth()
@rate_limit()
def api_upload_product_image(product_id: str):
    db = current_app.extensions["db"]
    cfg = current_app.config["APP_CONFIG"]
    bucket = current_app.extensions.get("storage_bucket")
    product = get_product(db, g.retailer_id, product_id)
    if not product:
        return jsonify({"error": "Product not found."}), 404

    if "image" not in request.files:
        return jsonify({"error": "Multipart field 'image' is required."}), 400
    file_obj = request.files["image"]
    data = file_obj.read()
    try:
        url = upload_product_image(
            storage_bucket=bucket,
            retailer_id=g.retailer_id,
            product_id=product_id,
            file_bytes=data,
            content_type=file_obj.mimetype or "",
            app_static_dir=current_app.static_folder,
            allow_local_dev_fallback=not cfg.is_production,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 503

    images = list(product.get("images") or [])
    if len(images) >= 10:
        return jsonify({"error": "Maximum of 10 images per product reached."}), 400
    images.append(url)
    updated = update_product(db, g.retailer_id, product_id, {"images": images}, actor_uid=g.user_uid)
    return jsonify({"url": url, "product": updated}), 201


@products_bp.get("/categories")
@require_auth()
def api_list_categories():
    db = current_app.extensions["db"]
    return jsonify({"categories": list_categories(db, g.retailer_id)})


@products_bp.post("/categories")
@require_auth()
def api_create_category():
    db = current_app.extensions["db"]
    body = request.get_json(silent=True) or {}
    try:
        cat = save_category(db, g.retailer_id, body.get("name", ""), body.get("description", ""))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"category": cat}), 201


@products_bp.delete("/categories/<category_id>")
@require_auth()
def api_delete_category(category_id: str):
    db = current_app.extensions["db"]
    if not delete_category(db, g.retailer_id, category_id):
        return jsonify({"error": "Category not found."}), 404
    return jsonify({"ok": True})
