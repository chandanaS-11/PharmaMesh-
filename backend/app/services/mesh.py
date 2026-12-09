"""The 'mesh': recommend stock transfers between stores.

Idea: a store holding stock that is *expected to expire unsold* (surplus) can send it to a nearby store that is
*running short* and can sell it before it expires. Everything is explained so a pharmacist can approve or reject.
"""
from datetime import date
from math import floor

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import COVER_TARGET_DAYS, MIN_TRANSFER_SHELF_DAYS, TRANSIT_DAYS
from ..models import Batch, Store, Transfer
from .forecasting import forecast_all
from .risk import expected_unsold
from .stock import group_by_pair, haversine_km, stock_rows


def recommend_transfers(db: Session, today: date, store_id: int | None = None) -> dict | None:
    fc = forecast_all(db, today)
    if fc is None:
        return None
    demand = {k: float(fc["yhat"][i].mean()) for k, i in fc["index"].items()}
    stores = {s.id: s for s in db.scalars(select(Store))}
    rows = stock_rows(db, today)
    by_pair = group_by_pair(rows)

    pending_rows = db.execute(
        select(Transfer.from_store_id, Transfer.to_store_id, Transfer.batch_id, Transfer.quantity, Batch.medicine_id)
        .join(Batch, Transfer.batch_id == Batch.id)
        .where(Transfer.status == "pending")
    ).all()
    pending_in: dict[tuple[int, int], int] = {}
    pending_keys: set[tuple[int, int, int]] = set()
    for f_id, t_id, b_id, qty, m_id in pending_rows:
        pending_in[(int(t_id), int(m_id))] = pending_in.get((int(t_id), int(m_id)), 0) + int(qty)
        pending_keys.add((int(f_id), int(t_id), int(b_id)))

    # 1) supply: unreserved units per batch expected to expire unsold at the holding store
    sources = []
    for (s_id, m_id), lines in by_pair.items():
        live = [l for l in lines if not l["expired"] and l["available_quantity"] > 0]
        if not live:
            continue
        d = demand.get((s_id, m_id), 0.0)
        unsold = expected_unsold(
            [{"batch_id": l["batch_id"], "qty": l["available_quantity"], "expiry": l["_expiry"]} for l in live],
            d,
            today,
        )
        for l in live:
            u = int(unsold[l["batch_id"]])
            if u >= 1 and l["days_to_expiry"] >= MIN_TRANSFER_SHELF_DAYS:
                sources.append({**l, "at_risk": u, "sender_daily": d})
    sources.sort(key=lambda x: -(x["at_risk"] * x["cost_price"]))

    # 2) demand: stores that will run short of this medicine (accounting for pending incoming stock)
    need, cover = {}, {}
    medicines = {m for (_, m) in demand}
    for s_id in stores:
        for m_id in medicines:
            d = demand.get((s_id, m_id), 0.0)
            if d <= 0.05:
                continue
            usable = sum(l["quantity"] for l in by_pair.get((s_id, m_id), []) if not l["expired"])
            effective = usable + pending_in.get((s_id, m_id), 0)
            days_cover = effective / d
            if days_cover < COVER_TARGET_DAYS:
                need[(s_id, m_id)] = max(0, int(round(d * COVER_TARGET_DAYS - effective)))
                cover[(s_id, m_id)] = days_cover

    # 3) greedy matching: biggest value at risk first; neediest and nearest receiver first
    recs = []
    for src in sources:
        left = src["at_risk"]
        s_from = stores[src["store_id"]]
        cands = []
        for (r_id, m_id), n in need.items():
            if m_id != src["medicine_id"] or r_id == src["store_id"] or n <= 0:
                continue
            dist = haversine_km(s_from.latitude, s_from.longitude, stores[r_id].latitude, stores[r_id].longitude)
            cands.append((cover[(r_id, m_id)], dist, r_id))
        for days_cover, dist, r_id in sorted(cands):
            if left <= 0:
                break
            m_id = src["medicine_id"]
            if (src["store_id"], r_id, src["batch_id"]) in pending_keys:
                continue
            shortage_qty = need[(r_id, m_id)]
            sellable = floor(demand[(r_id, m_id)] * max(src["days_to_expiry"] - TRANSIT_DAYS, 0))  # receiver must sell it before expiry
            qty = min(left, shortage_qty, sellable)
            if qty < 1:
                continue
            available_before = left
            need[(r_id, m_id)] -= qty
            left -= qty
            recs.append({
                "medicine_id": m_id, "medicine_name": src["medicine_name"],
                "from_store_id": src["store_id"], "from_store_name": src["store_name"],
                "to_store_id": r_id, "to_store_name": stores[r_id].name,
                "batch_id": src["batch_id"], "batch_no": src["batch_no"], "expiry_date": src["expiry_date"],
                "days_to_expiry": src["days_to_expiry"], "quantity": int(qty),
                "available_transferable_qty": int(available_before),
                "destination_shortage_qty": int(shortage_qty),
                "destination_daily_demand": round(demand[(r_id, m_id)], 2),
                "distance_km": round(dist, 1),
                "receiver_days_of_cover": round(days_cover, 1),
                "value_saved": round(qty * src["cost_price"], 2),
                "reason": (f"{src['store_name']} is expected to leave {src['at_risk']} units unsold before expiry; "
                           f"{stores[r_id].name} has only {days_cover:.1f} days of cover (short by {shortage_qty} units) "
                           f"and can sell {qty} units before {src['expiry_date']}."),
            })
    if store_id is not None:
        recs = [r for r in recs if r["from_store_id"] == store_id or r["to_store_id"] == store_id]
    recs.sort(key=lambda r: -r["value_saved"])
    return {"recommendations": recs, "total_value_saved": round(sum(r["value_saved"] for r in recs), 2),
            "rules": {"min_shelf_days_to_transfer": MIN_TRANSFER_SHELF_DAYS, "target_cover_days": COVER_TARGET_DAYS,
                      "transit_days": TRANSIT_DAYS}}
