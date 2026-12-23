"""Product catalog and atomic inventory management per retailer."""

from __future__ import annotations

import secrets
from typing import Any, Dict, List, Optional

from app.repositories.base import log_audit, now_ms, retailer_path, round_money, to_int
from app.security import sanitize_text


def _normalize_variants(raw_variants: Any) -> List[Dict[str, Any]]:
    if not isinstance(raw_variants, list):
        return []
    result: List[Dict[str, Any]] = []
    for idx, var in enumerate(raw_variants[:50]):
        if not isinstance(var, dict):
            continue
        vid = sanitize_text(var.get("id"), 60) or f"var_{idx + 1}_{secrets.token_hex(2)}"
        size = sanitize_text(var.get("size"), 40)
        color = sanitize_text(var.get("color"), 40)
        sku = sanitize_text(var.get("sku"), 60)
        stock = max(0, to_int(var.get("stockQuantity", var.get("stock", 0)), 0))
        price_override = var.get("price")
        entry: Dict[str, Any] = {
            "id": vid,
            "size": size,
            "color": color,
            "sku": sku,
            "stockQuantity": stock,
            "available": bool(var.get("available", True)),
        }
        if price_override not in (None, ""):
            entry["price"] = max(0.0, round_money(price_override))
        result.append(entry)
    return result


def _normalize_str_list(raw: Any, limit: int = 30, max_len: int = 60) -> List[str]:
    if isinstance(raw, str):
        items = [x.strip() for x in raw.split(",") if x.strip()]
    elif isinstance(raw, list):
        items = [sanitize_text(x, max_len) for x in raw if sanitize_text(x, max_len)]
    else:
        return []
    # Deduplicate preserving order
    seen = set()
    out = []
    for item in items[:limit]:
        low = item.lower()
        if low not in seen:
            seen.add(low)
            out.append(item)
    return out


def _normalize_images(raw: Any) -> List[str]:
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    out = []
    for item in raw[:10]:
        if isinstance(item, dict):
            url = sanitize_text(item.get("url"), 1000)
        else:
            url = sanitize_text(item, 1000)
        if url and (url.startswith("https://") or url.startswith("http://") or url.startswith("/")):
            out.append(url)
    return out


def compute_product_stock(product: Dict[str, Any]) -> int:
    variants = product.get("variants") or []
    if variants:
        return sum(max(0, to_int(v.get("stockQuantity", 0), 0)) for v in variants)
    return max(0, to_int(product.get("stockQuantity", 0), 0))


def effective_unit_price(product: Dict[str, Any], variant: Optional[Dict[str, Any]] = None) -> tuple[float, float]:
    """Return (effective_price, original_price) for a product/variant strictly from DB."""
    base_price = max(0.0, round_money(product.get("price", 0)))
    discount_price_raw = product.get("discountPrice")
    has_discount = discount_price_raw not in (None, "", 0, 0.0)
    discount_price = max(0.0, round_money(discount_price_raw)) if has_discount else 0.0

    if variant and variant.get("price") not in (None, ""):
        v_price = max(0.0, round_money(variant["price"]))
        return v_price, v_price

    if has_discount and 0 < discount_price < base_price:
        return discount_price, base_price
    return base_price, base_price


def decorate_product(product_id: str, data: Dict[str, Any]) -> Dict[str, Any]:
    item = dict(data)
    item["id"] = product_id
    stock = compute_product_stock(item)
    item["stockQuantity"] = stock
    threshold = max(0, to_int(item.get("lowStockThreshold", 5), 5))
    item["lowStockThreshold"] = threshold
    item["isLowStock"] = item.get("status", "active") == "active" and 0 < stock <= threshold
    item["isOutOfStock"] = stock <= 0
    eff, orig = effective_unit_price(item)
    item["effectivePrice"] = eff
    item["originalPrice"] = orig
    item["images"] = item.get("images") or []
    item["sizes"] = item.get("sizes") or []
    item["colors"] = item.get("colors") or []
    item["variants"] = item.get("variants") or []
    return item


def _sync_inventory_record(db: Any, retailer_id: str, product_id: str, product: Dict[str, Any]) -> None:
    stock = compute_product_stock(product)
    threshold = max(0, to_int(product.get("lowStockThreshold", 5), 5))
    db.set(
        retailer_path(retailer_id, "inventory", product_id),
        {
            "productId": product_id,
            "stockQuantity": stock,
            "lowStockThreshold": threshold,
            "lowStock": 0 < stock <= threshold,
            "outOfStock": stock <= 0,
            "updatedAt": now_ms(),
        },
    )


def create_product(db: Any, retailer_id: str, data: Dict[str, Any], actor_uid: str) -> Dict[str, Any]:
    name = sanitize_text(data.get("name"), 160)
    if not name:
        raise ValueError("Product name is required.")
    price = max(0.0, round_money(data.get("price", 0)))
    if price <= 0:
        raise ValueError("Product price must be greater than zero.")

    discount_raw = data.get("discountPrice")
    discount_price: Optional[float] = None
    if discount_raw not in (None, ""):
        dp = round_money(discount_raw)
        if dp < 0 or dp >= price:
            raise ValueError("Discount price must be non-negative and lower than the regular price.")
        discount_price = dp if dp > 0 else None

    variants = _normalize_variants(data.get("variants"))
    sizes = _normalize_str_list(data.get("sizes"))
    colors = _normalize_str_list(data.get("colors"))
    if variants:
        if not sizes:
            sizes = _normalize_str_list([v.get("size", "") for v in variants])
        if not colors:
            colors = _normalize_str_list([v.get("color", "") for v in variants])
        stock = sum(v["stockQuantity"] for v in variants)
    else:
        stock = max(0, to_int(data.get("stockQuantity", 0), 0))

    product_id = f"prod_{secrets.token_hex(5)}"
    ts = now_ms()
    record: Dict[str, Any] = {
        "name": name,
        "description": sanitize_text(data.get("description"), 2500),
        "price": price,
        "discountPrice": discount_price,
        "category": sanitize_text(data.get("category"), 80) or "General",
        "sku": sanitize_text(data.get("sku"), 64),
        "stockQuantity": stock,
        "lowStockThreshold": max(0, to_int(data.get("lowStockThreshold", 5), 5)),
        "sizes": sizes,
        "colors": colors,
        "variants": variants,
        "images": _normalize_images(data.get("images")),
        "available": bool(data.get("available", True)),
        "status": "archived" if data.get("status") == "archived" else "active",
        "createdAt": ts,
        "updatedAt": ts,
    }

    db.set(retailer_path(retailer_id, "products", product_id), record)
    _sync_inventory_record(db, retailer_id, product_id, record)
    log_audit(db, retailer_id, "product_created", actor_uid=actor_uid, target_type="product", target_id=product_id, metadata={"name": name, "price": price})
    return decorate_product(product_id, record)


def get_product(db: Any, retailer_id: str, product_id: str) -> Optional[Dict[str, Any]]:
    raw = db.get(retailer_path(retailer_id, "products", product_id))
    if not raw or not isinstance(raw, dict):
        return None
    return decorate_product(product_id, raw)


def update_product(db: Any, retailer_id: str, product_id: str, data: Dict[str, Any], actor_uid: str) -> Optional[Dict[str, Any]]:
    path = retailer_path(retailer_id, "products", product_id)
    existing = db.get(path)
    if not existing or not isinstance(existing, dict):
        return None

    updated = dict(existing)
    if "name" in data:
        name = sanitize_text(data["name"], 160)
        if not name:
            raise ValueError("Product name cannot be empty.")
        updated["name"] = name
    if "description" in data:
        updated["description"] = sanitize_text(data["description"], 2500)
    if "price" in data:
        price = max(0.0, round_money(data["price"]))
        if price <= 0:
            raise ValueError("Product price must be greater than zero.")
        updated["price"] = price
    if "discountPrice" in data:
        raw_dp = data["discountPrice"]
        if raw_dp in (None, "", 0, "0"):
            updated["discountPrice"] = None
        else:
            dp = round_money(raw_dp)
            if dp < 0 or dp >= updated["price"]:
                raise ValueError("Discount price must be lower than the regular price.")
            updated["discountPrice"] = dp
    if updated.get("discountPrice") is not None and updated["discountPrice"] >= updated["price"]:
        updated["discountPrice"] = None

    if "category" in data:
        updated["category"] = sanitize_text(data["category"], 80) or "General"
    if "sku" in data:
        updated["sku"] = sanitize_text(data["sku"], 64)
    if "lowStockThreshold" in data:
        updated["lowStockThreshold"] = max(0, to_int(data["lowStockThreshold"], 5))
    if "sizes" in data:
        updated["sizes"] = _normalize_str_list(data["sizes"])
    if "colors" in data:
        updated["colors"] = _normalize_str_list(data["colors"])
    if "variants" in data:
        updated["variants"] = _normalize_variants(data["variants"])
        if updated["variants"]:
            updated["stockQuantity"] = sum(v["stockQuantity"] for v in updated["variants"])
    elif "stockQuantity" in data and not updated.get("variants"):
        updated["stockQuantity"] = max(0, to_int(data["stockQuantity"], 0))
    if "images" in data:
        updated["images"] = _normalize_images(data["images"])
    if "available" in data:
        updated["available"] = bool(data["available"])
    if "status" in data and data["status"] in ("active", "archived"):
        updated["status"] = data["status"]

    updated["updatedAt"] = now_ms()
    db.set(path, updated)
    _sync_inventory_record(db, retailer_id, product_id, updated)
    log_audit(db, retailer_id, "product_updated", actor_uid=actor_uid, target_type="product", target_id=product_id, metadata={"price": updated["price"], "stock": compute_product_stock(updated)})
    return decorate_product(product_id, updated)


def archive_or_delete_product(db: Any, retailer_id: str, product_id: str, hard_delete: bool, actor_uid: str) -> bool:
    path = retailer_path(retailer_id, "products", product_id)
    existing = db.get(path)
    if not existing:
        return False
    if hard_delete:
        db.delete(path)
        db.delete(retailer_path(retailer_id, "inventory", product_id))
        log_audit(db, retailer_id, "product_deleted", actor_uid=actor_uid, target_type="product", target_id=product_id)
    else:
        db.update(path, {"status": "archived", "available": False, "updatedAt": now_ms()})
        log_audit(db, retailer_id, "product_archived", actor_uid=actor_uid, target_type="product", target_id=product_id)
    return True


def list_products(
    db: Any,
    retailer_id: str,
    query: str = "",
    category: str = "",
    status: str = "active",
    available_only: bool = False,
    low_stock_only: bool = False,
    limit: int = 200,
) -> List[Dict[str, Any]]:
    raw = db.get(retailer_path(retailer_id, "products")) or {}
    q = (query or "").strip().lower()
    tokens = [t for t in q.split() if t]
    cat_filter = (category or "").strip().lower()
    results: List[Dict[str, Any]] = []

    for pid, pdata in raw.items():
        if not isinstance(pdata, dict):
            continue
        item = decorate_product(pid, pdata)
        if status and status != "all" and item.get("status", "active") != status:
            continue
        if available_only and not (item.get("available", True) and item["stockQuantity"] > 0):
            continue
        if low_stock_only and not (item["isLowStock"] or item["isOutOfStock"]):
            continue
        if cat_filter and cat_filter != "all" and item.get("category", "").lower() != cat_filter:
            continue
        if tokens:
            haystack = " ".join(
                [
                    item.get("name", ""),
                    item.get("description", ""),
                    item.get("category", ""),
                    item.get("sku", ""),
                    " ".join(item.get("sizes") or []),
                    " ".join(item.get("colors") or []),
                ]
            ).lower()
            if not all(tok in haystack for tok in tokens):
                continue
        results.append(item)

    results.sort(key=lambda p: p.get("updatedAt", 0), reverse=True)
    return results[: max(1, min(limit, 500))]


def match_variant(
    product: Dict[str, Any],
    variant_id: str = "",
    size: str = "",
    color: str = "",
) -> Optional[Dict[str, Any]]:
    variants = product.get("variants") or []
    if not variants:
        return None
    if variant_id:
        for v in variants:
            if v.get("id") == variant_id:
                return v
    s_low = (size or "").strip().lower()
    c_low = (color or "").strip().lower()
    for v in variants:
        vs = (v.get("size") or "").strip().lower()
        vc = (v.get("color") or "").strip().lower()
        size_ok = (not s_low) or (vs == s_low)
        color_ok = (not c_low) or (vc == c_low)
        if size_ok and color_ok:
            return v
    return None


def adjust_stock_atomic(
    db: Any,
    retailer_id: str,
    product_id: str,
    delta: int,
    variant_id: str = "",
) -> Dict[str, Any]:
    """Atomically reserve (negative delta) or restore (positive delta) stock using RTDB transaction."""
    path = retailer_path(retailer_id, "products", product_id)
    error_holder: Dict[str, str] = {}

    def _mutate(current: Any) -> Any:
        if not current or not isinstance(current, dict):
            error_holder["err"] = "Product not found."
            return current
        if current.get("status", "active") != "active":
            if delta < 0:
                error_holder["err"] = "Product is archived and cannot be ordered."
                return current
        variants = current.get("variants") or []
        if variants and variant_id:
            found = False
            new_variants = []
            for v in variants:
                nv = dict(v)
                if nv.get("id") == variant_id:
                    found = True
                    cur_qty = max(0, to_int(nv.get("stockQuantity", 0), 0))
                    new_qty = cur_qty + delta
                    if new_qty < 0:
                        error_holder["err"] = f"Insufficient stock for selected variant (available: {cur_qty})."
                        return current
                    nv["stockQuantity"] = new_qty
                new_variants.append(nv)
            if not found:
                error_holder["err"] = "Selected variant not found."
                return current
            current = dict(current)
            current["variants"] = new_variants
            current["stockQuantity"] = sum(max(0, to_int(x.get("stockQuantity", 0), 0)) for x in new_variants)
            current["updatedAt"] = now_ms()
            return current
        elif variants and delta < 0 and not variant_id:
            error_holder["err"] = "Please specify a product variant (size/color)."
            return current
        else:
            cur_qty = max(0, to_int(current.get("stockQuantity", 0), 0))
            new_qty = cur_qty + delta
            if new_qty < 0:
                error_holder["err"] = f"Insufficient stock (available: {cur_qty})."
                return current
            current = dict(current)
            current["stockQuantity"] = new_qty
            current["updatedAt"] = now_ms()
            return current

    updated = db.transaction(path, _mutate)
    if "err" in error_holder:
        raise ValueError(error_holder["err"])
    if updated and isinstance(updated, dict):
        _sync_inventory_record(db, retailer_id, product_id, updated)
        return decorate_product(product_id, updated)
    raise ValueError("Product not found.")
