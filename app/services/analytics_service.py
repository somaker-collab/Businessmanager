"""Real-data dashboard statistics and date-filtered business analytics."""

from __future__ import annotations

import datetime
from collections import Counter, defaultdict
from typing import Any, Dict, Optional

from app.repositories.base import round_money
from app.repositories.conversations import list_conversations, list_customers
from app.repositories.orders import ORDER_STATUSES, list_orders
from app.repositories.products import list_products

EXCLUDED_REVENUE_STATUSES = {"rejected", "cancelled"}


def _day_key(ts_ms: int) -> str:
    dt = datetime.datetime.fromtimestamp(ts_ms / 1000.0, tz=datetime.timezone.utc)
    return dt.strftime("%Y-%m-%d")


def _month_key(ts_ms: int) -> str:
    dt = datetime.datetime.fromtimestamp(ts_ms / 1000.0, tz=datetime.timezone.utc)
    return dt.strftime("%Y-%m")


def _parse_date_start_ms(date_str: str) -> Optional[int]:
    if not date_str:
        return None
    try:
        dt = datetime.datetime.strptime(date_str.strip(), "%Y-%m-%d").replace(
            tzinfo=datetime.timezone.utc
        )
        return int(dt.timestamp() * 1000)
    except ValueError:
        return None


def _parse_date_end_ms(date_str: str) -> Optional[int]:
    start = _parse_date_start_ms(date_str)
    if start is None:
        return None
    return start + 86_400_000 - 1


def compute_dashboard_summary(db: Any, retailer_id: str) -> Dict[str, Any]:
    """Compute live KPI counters strictly from real Firebase records."""
    orders = list_orders(db, retailer_id, limit=500)
    products = list_products(db, retailer_id, status="active", limit=500)
    conversations = list_conversations(db, retailer_id, limit=300)
    customers = list_customers(db, retailer_id, limit=500)

    today_str = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    total_sales = 0.0
    today_sales = 0.0
    pending_orders = 0
    accepted_orders = 0
    delivered_orders = 0

    for o in orders:
        st = o.get("status", "")
        amt = float(o.get("totalAmount", 0) or 0)
        if st not in EXCLUDED_REVENUE_STATUSES:
            total_sales += amt
            if _day_key(int(o.get("createdAt", 0) or 0)) == today_str:
                today_sales += amt
        if st == "pending_confirmation":
            pending_orders += 1
        elif st == "accepted":
            accepted_orders += 1
        elif st == "delivered":
            delivered_orders += 1

    low_stock_products = sum(1 for p in products if p.get("isLowStock") or p.get("isOutOfStock"))
    unread_conversations = sum(1 for c in conversations if int(c.get("unreadCount", 0) or 0) > 0)
    ai_handled_conversations = sum(1 for c in conversations if int(c.get("aiHandledCount", 0) or 0) > 0)

    return {
        "totalSales": round_money(total_sales),
        "todaySales": round_money(today_sales),
        "totalOrders": len(orders),
        "pendingOrders": pending_orders,
        "acceptedOrders": accepted_orders,
        "deliveredOrders": delivered_orders,
        "totalProducts": len(products),
        "lowStockProducts": low_stock_products,
        "unreadConversations": unread_conversations,
        "aiHandledConversations": ai_handled_conversations,
        "totalCustomers": len(customers),
        "recentOrders": orders[:5],
        "lowStockItems": [p for p in products if p.get("isLowStock") or p.get("isOutOfStock")][:6],
        "needsAttentionConversations": [c for c in conversations if c.get("needsHumanAttention")][:5],
    }


def compute_analytics(
    db: Any,
    retailer_id: str,
    date_from: str = "",
    date_to: str = "",
) -> Dict[str, Any]:
    """Compute complete date-filtered business analytics from actual records."""
    start_ms = _parse_date_start_ms(date_from)
    end_ms = _parse_date_end_ms(date_to)

    all_orders = list_orders(db, retailer_id, limit=500)
    all_conversations = list_conversations(db, retailer_id, limit=300)
    all_customers = list_customers(db, retailer_id, limit=500)

    def _in_range(ts_val: Any) -> bool:
        ts = int(ts_val or 0)
        if start_ms is not None and ts < start_ms:
            return False
        if end_ms is not None and ts > end_ms:
            return False
        return True

    orders = [o for o in all_orders if _in_range(o.get("createdAt"))]
    conversations = [c for c in all_conversations if _in_range(c.get("createdAt"))]
    new_customers = [c for c in all_customers if _in_range(c.get("createdAt"))]

    now_utc = datetime.datetime.now(datetime.timezone.utc)
    today_key = now_utc.strftime("%Y-%m-%d")
    month_key = now_utc.strftime("%Y-%m")

    total_revenue = 0.0
    daily_revenue = 0.0
    monthly_revenue = 0.0
    revenue_by_day: Dict[str, float] = defaultdict(float)
    revenue_by_month: Dict[str, float] = defaultdict(float)
    sales_by_platform: Dict[str, float] = defaultdict(float)
    orders_by_platform: Counter[str] = Counter()
    orders_by_status: Counter[str] = Counter()
    product_stats: Dict[str, Dict[str, Any]] = {}

    for o in orders:
        st = o.get("status", "pending_confirmation")
        orders_by_status[st] += 1
        plat = o.get("platform", "manual") or "manual"
        orders_by_platform[plat] += 1
        if st in EXCLUDED_REVENUE_STATUSES:
            continue

        amt = float(o.get("totalAmount", 0) or 0)
        ts = int(o.get("createdAt", 0) or 0)
        dk = _day_key(ts)
        mk = _month_key(ts)
        total_revenue += amt
        if dk == today_key:
            daily_revenue += amt
        if mk == month_key:
            monthly_revenue += amt
        revenue_by_day[dk] += amt
        revenue_by_month[mk] += amt
        sales_by_platform[plat] += amt

        for item in o.get("items") or []:
            pid = item.get("productId") or item.get("productName", "unknown")
            entry = product_stats.setdefault(
                pid,
                {
                    "productId": pid,
                    "productName": item.get("productName", "Product"),
                    "quantitySold": 0,
                    "revenue": 0.0,
                },
            )
            entry["quantitySold"] += int(item.get("quantity", 0) or 0)
            entry["revenue"] = round_money(entry["revenue"] + float(item.get("lineTotal", 0) or 0))

    top_products = sorted(product_stats.values(), key=lambda x: x["revenue"], reverse=True)[:10]

    ai_handled = sum(1 for c in conversations if int(c.get("aiHandledCount", 0) or 0) > 0)
    human_handled = sum(1 for c in conversations if int(c.get("humanHandledCount", 0) or 0) > 0)
    all_resp_times = []
    for c in conversations:
        all_resp_times.extend(int(t) for t in (c.get("responseTimesMs") or []) if t is not None)
    avg_response_seconds = (
        round((sum(all_resp_times) / len(all_resp_times)) / 1000.0, 1) if all_resp_times else 0.0
    )

    valid_orders = sum(1 for o in orders if o.get("status") not in EXCLUDED_REVENUE_STATUSES)
    conv_denom = max(len(conversations), 0)
    conversion_rate = round((valid_orders / conv_denom) * 100.0, 1) if conv_denom > 0 else 0.0

    return {
        "range": {"from": date_from, "to": date_to},
        "totalRevenue": round_money(total_revenue),
        "dailyRevenue": round_money(daily_revenue),
        "monthlyRevenue": round_money(monthly_revenue),
        "totalOrders": len(orders),
        "ordersByStatus": {st: int(orders_by_status.get(st, 0)) for st in ORDER_STATUSES},
        "salesByPlatform": {k: round_money(v) for k, v in sorted(sales_by_platform.items())},
        "ordersByPlatform": dict(orders_by_platform),
        "dailySeries": [
            {"date": k, "revenue": round_money(revenue_by_day[k])}
            for k in sorted(revenue_by_day.keys())[-30:]
        ],
        "monthlySeries": [
            {"month": k, "revenue": round_money(revenue_by_month[k])}
            for k in sorted(revenue_by_month.keys())[-12:]
        ],
        "topProducts": top_products,
        "totalCustomers": len(all_customers),
        "newCustomers": len(new_customers),
        "aiHandledConversations": ai_handled,
        "humanHandledConversations": human_handled,
        "conversionRate": conversion_rate,
        "avgResponseSeconds": avg_response_seconds,
    }
