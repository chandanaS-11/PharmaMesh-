from datetime import date, datetime, time, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import NEAR_EXPIRY_DAYS
from ..models import DailySales, Medicine, Sale, Store, Transfer
from .alerts import generate_alerts
from .stock import stock_rows


def summary(db: Session, today: date, store_id: int | None = None) -> dict:
    rows = stock_rows(db, today, store_id=store_id)
    live = [r for r in rows if not r["expired"]]
    near = [r for r in live if r["days_to_expiry"] <= NEAR_EXPIRY_DAYS]
    expired = [r for r in rows if r["expired"]]
    alerts = generate_alerts(db, today, store_id=store_id)
    counts: dict[str, int] = {}
    for a in alerts:
        counts[a["type"]] = counts.get(a["type"], 0) + 1
    start = datetime.combine(today, time.min)

    q_today = select(func.coalesce(func.sum(Sale.quantity * Sale.unit_price), 0.0)).where(Sale.sold_at >= start)
    q_week = select(func.coalesce(func.sum(Sale.quantity * Sale.unit_price), 0.0)).where(Sale.sold_at >= start - timedelta(days=6))
    q_pending = select(func.count(Transfer.id)).where(Transfer.status == "pending")
    if store_id is not None:
        q_today = q_today.where(Sale.store_id == store_id)
        q_week = q_week.where(Sale.store_id == store_id)
        q_pending = q_pending.where(or_(Transfer.from_store_id == store_id, Transfer.to_store_id == store_id))

    sales_today = db.scalar(q_today) or 0.0
    sales_week = db.scalar(q_week) or 0.0
    per_store: dict[int, dict] = {}
    by_category: dict[str, dict] = {}
    for r in rows:
        d = per_store.setdefault(r["store_id"], {"store_id": r["store_id"], "store_name": r["store_name"], "units": 0, "stock_value": 0.0, "near_expiry_value": 0.0})
        d["units"] += r["quantity"]
        d["stock_value"] += r["value_at_cost"]
        if not r["expired"] and r["days_to_expiry"] <= NEAR_EXPIRY_DAYS:
            d["near_expiry_value"] += r["value_at_cost"]

        c = by_category.setdefault(r["category"], {"category": r["category"], "units": 0, "stock_value": 0.0, "near_expiry_value": 0.0})
        if not r["expired"]:
            c["units"] += r["quantity"]
            c["stock_value"] += r["value_at_cost"]
            if r["days_to_expiry"] <= NEAR_EXPIRY_DAYS:
                c["near_expiry_value"] += r["value_at_cost"]
    for d in per_store.values():
        d["stock_value"], d["near_expiry_value"] = round(d["stock_value"], 2), round(d["near_expiry_value"], 2)
    for c in by_category.values():
        c["stock_value"], c["near_expiry_value"] = round(c["stock_value"], 2), round(c["near_expiry_value"], 2)
    return {
        "stores": 1 if store_id is not None else db.scalar(select(func.count(Store.id))),
        "medicines": db.scalar(select(func.count(Medicine.id))),
        "total_units": sum(r["quantity"] for r in live),
        "stock_value": round(sum(r["value_at_cost"] for r in live), 2),
        "near_expiry_value": round(sum(r["value_at_cost"] for r in near), 2),
        "expired_value": round(sum(r["value_at_cost"] for r in expired), 2),
        "alerts_total": len(alerts), "alerts_by_type": counts,
        "critical_alerts": sum(1 for a in alerts if a["severity"] == "critical"),
        "pending_transfers": db.scalar(q_pending),
        "sales_today": round(float(sales_today), 2), "sales_last_7_days": round(float(sales_week), 2),
        "per_store": sorted(per_store.values(), key=lambda d: d["store_id"]),
        "by_category": sorted(by_category.values(), key=lambda c: -c["stock_value"]),
    }


def sales_trend(db: Session, today: date, days: int, store_id: int | None = None) -> list[dict]:
    start = today - timedelta(days=days - 1)
    q = (
        select(DailySales.date, func.sum(DailySales.quantity))
        .where(DailySales.date >= start, DailySales.date <= today)
    )
    if store_id is not None:
        q = q.where(DailySales.store_id == store_id)
    rows = db.execute(q.group_by(DailySales.date).order_by(DailySales.date)).all()
    totals = {day: int(units or 0) for day, units in rows}
    return [
        {"date": (start + timedelta(days=offset)).isoformat(),
         "units": totals.get(start + timedelta(days=offset), 0)}
        for offset in range(days)
    ]
