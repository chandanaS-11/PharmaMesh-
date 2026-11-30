"""Rule-based alerts. Fast and explainable: no ML model needed, only recent sales statistics."""
from datetime import date, timedelta
from math import ceil, sqrt

from sqlalchemy.orm import Session

from ..config import LEAD_TIME_DAYS, NEAR_EXPIRY_DAYS, SAFETY_Z
from ..models import Medicine, Store
from .history import recent_demand_stats
from .risk import expected_unsold
from .stock import group_by_pair, stock_rows

SEVERITY_ORDER = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def generate_alerts(db: Session, today: date, store_id: int | None = None) -> list[dict]:
    rows = stock_rows(db, today, store_id=store_id)
    stats = recent_demand_stats(db, today - timedelta(days=1), days=28)
    alerts: list[dict] = []

    def add(kind, severity, r, message, quantity=None, value=None):
        alerts.append({"type": kind, "severity": severity, "store_id": r["store_id"], "store_name": r["store_name"],
                       "medicine_id": r["medicine_id"], "medicine_name": r["medicine_name"],
                       "batch_id": r.get("batch_id"), "batch_no": r.get("batch_no"),
                       "days_to_expiry": r.get("days_to_expiry"), "quantity": quantity,
                       "value": round(value, 2) if value is not None else None, "message": message})

    for r in rows:                                               # batch-level expiry alerts
        v = r["quantity"] * r["cost_price"]
        if r["expired"]:
            add("expired", "critical", r, f"{r['quantity']} units of batch {r['batch_no']} expired {-r['days_to_expiry']} days ago. Remove from shelf.", r["quantity"], v)
        elif r["days_to_expiry"] <= NEAR_EXPIRY_DAYS:
            sev = "high" if r["days_to_expiry"] <= 30 else "medium"
            add("near_expiry", sev, r, f"{r['quantity']} units of batch {r['batch_no']} expire in {r['days_to_expiry']} days.", r["quantity"], v)

    seen_pairs = set()
    for (s_id, m_id), lines in group_by_pair(rows).items():      # medicine-level alerts
        seen_pairs.add((s_id, m_id))
        mean, std = stats.get((s_id, m_id), (0.0, 0.0))
        live = [l for l in lines if not l["expired"]]
        usable = sum(l["quantity"] for l in live)
        head = lines[0]
        if mean > 0:
            reorder_point = mean * LEAD_TIME_DAYS + SAFETY_Z * std * sqrt(LEAD_TIME_DAYS)
            if usable == 0:
                add("stockout", "critical", head, "Out of sellable stock while this medicine is still in demand.", 0)
            elif usable <= reorder_point:
                days = usable / mean
                add("low_stock", "high" if days < LEAD_TIME_DAYS else "medium", head,
                    f"Only {usable} units left (about {days:.1f} days of sales). Reorder point is {ceil(reorder_point)}.", usable)
        if live and mean >= 0:
            batches = [{"batch_id": l["batch_id"], "qty": l["quantity"], "expiry": l["_expiry"]} for l in live]
            unsold = expected_unsold(batches, mean, today)
            by_id = {l["batch_id"]: l for l in live}
            for b_id, u in unsold.items():
                if u >= 1 and by_id[b_id]["days_to_expiry"] > 0:
                    l = by_id[b_id]
                    val = u * l["cost_price"]
                    if val >= 100:
                        add("expiry_risk", "high" if val >= 1000 else "medium", l,
                            f"About {int(u)} of {l['quantity']} units of batch {l['batch_no']} are expected to expire unsold at current demand.", int(u), val)

    for (s_id, m_id), (mean, std) in stats.items():              # in demand but nothing on the shelf at all
        if (s_id, m_id) not in seen_pairs and mean > 0 and (store_id is None or s_id == store_id):
            m, s = db.get(Medicine, m_id), db.get(Store, s_id)
            alerts.append({"type": "stockout", "severity": "critical", "store_id": s_id, "store_name": s.name,
                           "medicine_id": m_id, "medicine_name": m.name, "batch_id": None, "batch_no": None,
                           "days_to_expiry": None, "quantity": 0, "value": None,
                           "message": "No stock at all while this medicine is still in demand."})
    alerts.sort(key=lambda a: (SEVERITY_ORDER[a["severity"]], -(a["value"] or 0)))
    return alerts
