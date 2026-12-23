"""Server-validated order quoting, creation, atomic inventory, and status transitions."""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional

from app.repositories.base import collection_path, log_audit, now_ms, round_money, to_int
from app.repositories.conversations import record_customer_order_stats, upsert_customer
from app.repositories.orders import (
    ALLOWED_TRANSITIONS,
    ORDER_STATUS_LABELS,
    RESTOCK_TARGET_STATUSES,
    append_order_history,
    create_order_record,
    delete_order_draft,
    get_idempotent_order_id,
    get_order,
    get_order_by_number,
    get_order_draft,
    list_orders,
    make_idempotency_key,
    save_idempotency_key,
    save_order_draft,
)
from app.repositories.products import (
    adjust_stock_atomic,
    effective_unit_price,
    get_product,
    match_variant,
)
from app.repositories.retailers import get_business_knowledge
from app.security import sanitize_text

logger = logging.getLogger(__name__)


def _compute_delivery_charge(knowledge: Dict[str, Any], subtotal: float) -> float:
    base_charge = max(0.0, round_money(knowledge.get("defaultDeliveryCharge", 0)))
    free_min = max(0.0, round_money(knowledge.get("freeDeliveryMinimum", 0)))
    if free_min > 0 and subtotal >= free_min:
        return 0.0
    return base_charge


def calculate_order_quote(
    db: Any,
    retailer_id: str,
    requested_items: List[Dict[str, Any]],
    save_draft: bool = False,
    customer_id: str = "",
    conversation_id: str = "",
    platform: str = "manual",
) -> Dict[str, Any]:
    """Calculate authoritative order totals strictly from Firebase product records.

    Never accepts prices, discounts, or totals supplied by the AI or client.
    """
    if not requested_items or not isinstance(requested_items, list):
        raise ValueError("At least one product item is required.")

    knowledge = get_business_knowledge(db, retailer_id)
    currency = knowledge.get("currency") or "NPR"

    priced_items: List[Dict[str, Any]] = []
    subtotal = 0.0
    discount_total = 0.0
    errors: List[str] = []

    for req in requested_items[:25]:
        if not isinstance(req, dict):
            continue
        product_id = sanitize_text(req.get("product_id") or req.get("productId"), 80)
        qty = max(0, to_int(req.get("quantity", 1), 1))
        if qty <= 0 or qty > 999:
            errors.append(f"Invalid quantity ({req.get('quantity')}) for product {product_id}.")
            continue

        product = get_product(db, retailer_id, product_id)
        if not product:
            errors.append(f"Product '{product_id}' was not found.")
            continue
        if product.get("status", "active") != "active" or not product.get("available", True):
            errors.append(f"'{product['name']}' is currently unavailable.")
            continue

        variant = None
        if product.get("variants"):
            variant = match_variant(
                product,
                variant_id=sanitize_text(req.get("variant_id") or req.get("variantId"), 80),
                size=sanitize_text(req.get("size"), 40),
                color=sanitize_text(req.get("color"), 40),
            )
            if not variant:
                available_opts = [
                    " / ".join(x for x in [v.get("size"), v.get("color")] if x)
                    for v in product["variants"]
                    if v.get("available", True) and to_int(v.get("stockQuantity", 0)) > 0
                ]
                errors.append(
                    f"Please specify a valid size/color variant for '{product['name']}'. "
                    f"Available: {', '.join(available_opts) or 'none'}."
                )
                continue
            if not variant.get("available", True):
                errors.append(f"The selected variant of '{product['name']}' is unavailable.")
                continue
            avail_stock = max(0, to_int(variant.get("stockQuantity", 0)))
        else:
            avail_stock = max(0, to_int(product.get("stockQuantity", 0)))

        if avail_stock < qty:
            errors.append(
                f"Only {avail_stock} unit(s) of '{product['name']}'"
                + (
                    f" ({variant.get('size', '')} {variant.get('color', '')})".rstrip()
                    if variant
                    else ""
                )
                + " currently in stock."
            )
            continue

        unit_price, original_price = effective_unit_price(product, variant)
        line_total = round_money(unit_price * qty)
        line_discount = round_money(max(0.0, original_price - unit_price) * qty)
        subtotal = round_money(subtotal + line_total)
        discount_total = round_money(discount_total + line_discount)

        priced_items.append(
            {
                "productId": product["id"],
                "productName": product["name"],
                "sku": (variant or {}).get("sku") or product.get("sku", ""),
                "variantId": variant["id"] if variant else "",
                "size": (variant or {}).get("size") or sanitize_text(req.get("size"), 40),
                "color": (variant or {}).get("color") or sanitize_text(req.get("color"), 40),
                "quantity": qty,
                "unitPrice": unit_price,
                "originalUnitPrice": original_price,
                "lineDiscount": line_discount,
                "lineTotal": line_total,
                "availableStock": avail_stock,
            }
        )

    if errors:
        return {
            "ok": False,
            "errors": errors,
            "items": priced_items,
            "currency": currency,
        }

    delivery_charge = _compute_delivery_charge(knowledge, subtotal)
    total_amount = round_money(subtotal + delivery_charge)
    quote: Dict[str, Any] = {
        "ok": True,
        "currency": currency,
        "items": priced_items,
        "subtotal": subtotal,
        "discountTotal": discount_total,
        "deliveryCharge": delivery_charge,
        "totalAmount": total_amount,
        "deliveryAreas": knowledge.get("deliveryAreas", ""),
        "paymentMethods": knowledge.get("paymentMethods", "Cash on Delivery"),
    }

    if save_draft and customer_id:
        draft = save_order_draft(
            db,
            retailer_id,
            {
                "customerId": customer_id,
                "conversationId": conversation_id,
                "platform": platform,
                "items": [
                    {
                        "productId": i["productId"],
                        "variantId": i["variantId"],
                        "size": i["size"],
                        "color": i["color"],
                        "quantity": i["quantity"],
                    }
                    for i in priced_items
                ],
                "totalAmount": total_amount,
                "subtotal": subtotal,
            },
        )
        quote["draftToken"] = draft["draftToken"]

    return quote


def create_validated_order(
    db: Any,
    retailer_id: str,
    requested_items: List[Dict[str, Any]],
    customer_name: str,
    delivery_address: str,
    customer_phone: str = "",
    payment_method: str = "Cash on Delivery",
    notes: str = "",
    platform: str = "manual",
    customer_id: str = "",
    external_customer_id: str = "",
    conversation_id: str = "",
    customer_confirmed: bool = False,
    draft_token: str = "",
    idempotency_key: str = "",
    source: str = "ai_chat",
    actor_uid: str = "ai",
) -> Dict[str, Any]:
    """Validate, atomically reserve stock, deduplicate, and persist a confirmed order."""
    if source == "ai_chat" and not customer_confirmed:
        raise ValueError("Explicit customer confirmation is required before submitting an order.")

    clean_name = sanitize_text(customer_name, 140)
    clean_addr = sanitize_text(delivery_address, 400)
    clean_phone = sanitize_text(customer_phone, 40)
    if not clean_name:
        raise ValueError("Customer name is required.")
    if not clean_addr:
        raise ValueError("Delivery address is required.")

    # Check explicit idempotency key FIRST so retries on last-in-stock orders succeed cleanly
    if idempotency_key:
        existing_oid = get_idempotent_order_id(db, retailer_id, idempotency_key)
        if existing_oid:
            existing_order = get_order(db, retailer_id, existing_oid)
            if existing_order:
                return {"ok": True, "duplicate": True, "order": existing_order}

    # Use draft items when supplied
    items_to_price = requested_items
    if draft_token:
        draft = get_order_draft(db, retailer_id, draft_token)
        if not draft:
            raise ValueError("Order quote expired. Please recalculate the order total and confirm again.")
        if customer_id and draft.get("customerId") and draft["customerId"] != customer_id:
            raise ValueError("Order draft does not belong to this customer.")
        if not items_to_price:
            items_to_price = draft.get("items") or []

    # Re-price strictly from live Firebase state
    quote = calculate_order_quote(db, retailer_id, items_to_price, save_draft=False)
    if not quote.get("ok"):
        raise ValueError(" ".join(quote.get("errors") or ["Invalid order items."]))

    # Duplicate order protection (fingerprint fallback when no explicit idempotency key)
    item_fp = ",".join(
        sorted(f"{i['productId']}:{i['variantId']}:{i['quantity']}" for i in quote["items"])
    )
    idem_key = idempotency_key or make_idempotency_key(
        retailer_id,
        customer_id or clean_phone or clean_name,
        draft_token or f"{item_fp}|{clean_addr.lower()}|{now_ms() // 120_000}",
    )
    if not idempotency_key:
        existing_oid = get_idempotent_order_id(db, retailer_id, idem_key)
        if existing_oid:
            existing_order = get_order(db, retailer_id, existing_oid)
            if existing_order:
                return {"ok": True, "duplicate": True, "order": existing_order}

    # Ensure customer record exists
    if not customer_id and external_customer_id and platform != "manual":
        cust = upsert_customer(
            db,
            retailer_id,
            platform=platform,
            external_id=external_customer_id,
            name=clean_name,
            phone=clean_phone,
            address=clean_addr,
        )
        customer_id = cust["id"]
    elif not customer_id:
        ext_fallback = clean_phone or f"manual_{clean_name.lower().replace(' ', '_')[:32]}"
        cust = upsert_customer(
            db,
            retailer_id,
            platform=platform,
            external_id=ext_fallback,
            name=clean_name,
            phone=clean_phone,
            address=clean_addr,
        )
        customer_id = cust["id"]
        external_customer_id = external_customer_id or ext_fallback
    else:
        # Update customer contact & delivery address
        upsert_customer(
            db,
            retailer_id,
            platform=platform,
            external_id=external_customer_id or customer_id,
            name=clean_name,
            phone=clean_phone,
            address=clean_addr,
        )

    # Atomically reserve inventory; roll back prior reservations if any line fails
    reserved: List[tuple[str, str, int]] = []
    try:
        for item in quote["items"]:
            adjust_stock_atomic(
                db,
                retailer_id,
                item["productId"],
                delta=-item["quantity"],
                variant_id=item["variantId"],
            )
            reserved.append((item["productId"], item["variantId"], item["quantity"]))
    except Exception:
        for pid, vid, qty in reserved:
            try:
                adjust_stock_atomic(db, retailer_id, pid, delta=qty, variant_id=vid)
            except Exception as rb_exc:
                logger.error("Failed to rollback stock for %s/%s: %s", pid, vid, rb_exc)
        raise

    order = create_order_record(
        db,
        retailer_id,
        {
            "customerId": customer_id,
            "customerName": clean_name,
            "customerPhone": clean_phone,
            "deliveryAddress": clean_addr,
            "platform": platform,
            "externalCustomerId": external_customer_id,
            "conversationId": conversation_id,
            "items": quote["items"],
            "subtotal": quote["subtotal"],
            "discountTotal": quote["discountTotal"],
            "deliveryCharge": quote["deliveryCharge"],
            "totalAmount": quote["totalAmount"],
            "currency": quote["currency"],
            "paymentMethod": sanitize_text(payment_method, 80) or "Cash on Delivery",
            "paymentStatus": "pending",
            "notes": notes,
            "stockReserved": True,
            "customerConfirmed": customer_confirmed,
            "source": source,
        },
        actor_uid=actor_uid,
    )

    save_idempotency_key(db, retailer_id, idem_key, order["id"])
    if draft_token:
        delete_order_draft(db, retailer_id, draft_token)
    record_customer_order_stats(db, retailer_id, customer_id, quote["totalAmount"], order_count_delta=1)

    return {"ok": True, "duplicate": False, "order": order}


def transition_order_status(
    db: Any,
    retailer_id: str,
    order_id: str,
    new_status: str,
    actor_uid: str,
    reason: str = "",
    note: str = "",
    notify_callback: Optional[Callable[[Dict[str, Any], str, str], Any]] = None,
) -> Dict[str, Any]:
    """Validate and apply an order status transition with stock restoration & notifications."""
    order = get_order(db, retailer_id, order_id)
    if not order:
        raise LookupError("Order not found.")

    current_status = order.get("status", "pending_confirmation")
    target = (new_status or "").strip().lower()
    allowed = ALLOWED_TRANSITIONS.get(current_status, ())
    if target not in allowed:
        raise ValueError(
            f"Invalid status transition from '{ORDER_STATUS_LABELS.get(current_status, current_status)}' "
            f"to '{ORDER_STATUS_LABELS.get(target, target)}'."
        )

    clean_reason = sanitize_text(reason, 400)
    if target == "rejected" and not clean_reason:
        clean_reason = "Out of stock or unable to fulfill."

    # Atomically restore stock once if rejecting or cancelling
    stock_restored = bool(order.get("stockRestored", False))
    if target in RESTOCK_TARGET_STATUSES and order.get("stockReserved") and not stock_restored:
        for item in order.get("items") or []:
            try:
                adjust_stock_atomic(
                    db,
                    retailer_id,
                    item["productId"],
                    delta=max(0, to_int(item.get("quantity", 0))),
                    variant_id=item.get("variantId", ""),
                )
            except Exception as exc:
                logger.error("Stock restore failed for order %s item %s: %s", order_id, item.get("productId"), exc)
        stock_restored = True
        record_customer_order_stats(
            db,
            retailer_id,
            order.get("customerId", ""),
            amount_delta=-float(order.get("totalAmount", 0)),
            order_count_delta=0,
        )

    ts = now_ms()
    updates: Dict[str, Any] = {
        "status": target,
        "statusLabel": ORDER_STATUS_LABELS.get(target, target),
        "stockRestored": stock_restored,
        "updatedAt": ts,
    }
    if target in ("rejected", "cancelled") and clean_reason:
        updates["rejectionReason"] = clean_reason
    if target == "delivered":
        updates["deliveredAt"] = ts

    db.update(collection_path("orders", retailer_id, order_id), updates)
    history_note = note or (f"Reason: {clean_reason}" if clean_reason else f"Status updated to {updates['statusLabel']}.")
    append_order_history(db, retailer_id, order_id, current_status, target, actor_uid, history_note)
    log_audit(
        db,
        retailer_id,
        "order_status_updated",
        actor_uid=actor_uid,
        target_type="order",
        target_id=order_id,
        metadata={"from": current_status, "to": target, "reason": clean_reason},
    )

    updated_order = get_order(db, retailer_id, order_id)
    assert updated_order is not None

    notification_result = None
    if notify_callback:
        try:
            notification_result = notify_callback(updated_order, target, clean_reason)
        except Exception as exc:
            logger.error("Order notification failed for %s: %s", order_id, exc)
            notification_result = {"status": "failed", "error": str(exc)}

    return {"order": updated_order, "notification": notification_result}


def lookup_customer_orders(
    db: Any,
    retailer_id: str,
    customer_id: str = "",
    order_number: str = "",
) -> List[Dict[str, Any]]:
    """Retrieve only orders belonging to the authenticated customer within this retailer."""
    if order_number:
        found = get_order_by_number(db, retailer_id, order_number)
        if not found:
            return []
        if customer_id and found.get("customerId") != customer_id:
            return []
        return [found]
    if not customer_id:
        return []
    return list_orders(db, retailer_id, customer_id=customer_id, limit=10)
