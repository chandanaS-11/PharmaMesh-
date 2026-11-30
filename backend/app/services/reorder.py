"""Reorder suggestions driven by the ML forecast."""
from datetime import date
from math import ceil, sqrt

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import LEAD_TIME_DAYS, REVIEW_DAYS, SAFETY_Z
from ..models import Medicine, Store
from .forecasting import forecast_all
from .stock import group_by_pair, stock_rows


def reorder_suggestions(db: Session, today: date, store_id: int | None = None) -> dict | None:
    fc = forecast_all(db, today)
    if fc is None:
        return None
    rows = stock_rows(db, today, store_id=store_id)
    usable_by_pair = {k: sum(l["quantity"] for l in v if not l["expired"]) for k, v in group_by_pair(rows).items()}
    meds = {m.id: m for m in db.scalars(select(Medicine))}
    stores = {s.id: s for s in db.scalars(select(Store))}
    out = []
    for (s_id, m_id), i in fc["index"].items():
        if store_id is not None and s_id != store_id:
            continue
        daily = fc["yhat"][i]
        mean = float(daily.mean())
        if mean <= 0.05:
            continue
        sigma = float(fc["Y"][i, -28:].std())
        demand_lead = float(daily[:LEAD_TIME_DAYS].sum())
        demand_cover = float(daily[:LEAD_TIME_DAYS + REVIEW_DAYS].sum())
        safety = SAFETY_Z * sigma * sqrt(LEAD_TIME_DAYS)
        reorder_point = demand_lead + safety
        usable = usable_by_pair.get((s_id, m_id), 0)
        if usable <= reorder_point:
            qty = max(1, ceil(demand_cover + safety - usable))
            out.append({"store_id": s_id, "store_name": stores[s_id].name, "medicine_id": m_id,
                        "medicine_name": meds[m_id].name, "usable_stock": usable,
                        "forecast_avg_daily": round(mean, 2), "days_of_cover": round(usable / mean, 1),
                        "reorder_point": ceil(reorder_point), "suggested_order_qty": qty,
                        "explanation": f"Forecast demand over lead time ({LEAD_TIME_DAYS} d) + {REVIEW_DAYS} d cover, plus safety stock {ceil(safety)}, minus stock on hand."})
    out.sort(key=lambda r: r["days_of_cover"])
    return {"lead_time_days": LEAD_TIME_DAYS, "cover_days": REVIEW_DAYS, "suggestions": out}
