"""Shared stock helpers used by billing, alerts, reorder, mesh and the dashboard."""
from collections import defaultdict
from datetime import date
from math import asin, cos, radians, sin, sqrt

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import Batch, Medicine, Stock, Store, Transfer


def pending_reserved_map(db: Session, store_id: int | None = None) -> dict[tuple[int, int], int]:
    """Units currently reserved by pending outgoing transfers, keyed by (from_store_id, batch_id)."""
    q = (select(Transfer.from_store_id, Transfer.batch_id, func.coalesce(func.sum(Transfer.quantity), 0))
         .where(Transfer.status == "pending")
         .group_by(Transfer.from_store_id, Transfer.batch_id))
    if store_id is not None:
        q = q.where(Transfer.from_store_id == store_id)
    return {(int(s_id), int(b_id)): int(qty) for s_id, b_id, qty in db.execute(q).all()}


def stock_rows(db: Session, today: date, store_id: int | None = None, medicine_id: int | None = None,
               include_zero: bool = False) -> list[dict]:
    """Every stock line joined with its batch, medicine and store, plus days to expiry."""
    reserved_map = pending_reserved_map(db, store_id=store_id)
    q = (select(Stock, Batch, Medicine, Store)
         .join(Batch, Stock.batch_id == Batch.id)
         .join(Medicine, Batch.medicine_id == Medicine.id)
         .join(Store, Stock.store_id == Store.id))
    if not include_zero:
        q = q.where(Stock.quantity > 0)
    if store_id is not None:
        q = q.where(Stock.store_id == store_id)
    if medicine_id is not None:
        q = q.where(Batch.medicine_id == medicine_id)
    q = q.order_by(Store.id, Medicine.name, Batch.expiry_date)
    out = []
    for s, b, m, st in db.execute(q).all():
        days = (b.expiry_date - today).days
        reserved = reserved_map.get((st.id, b.id), 0)
        available = max(0, s.quantity - reserved)
        out.append({
            "store_id": st.id, "store_name": st.name,
            "medicine_id": m.id, "medicine_name": m.name, "category": m.category,
            "prescription_only": m.prescription_only,
            "batch_id": b.id, "batch_no": b.batch_no, "expiry_date": b.expiry_date.isoformat(),
            "days_to_expiry": days, "expired": days < 0,
            "quantity": s.quantity, "reserved_quantity": reserved, "available_quantity": available,
            "cost_price": b.cost_price, "mrp": b.mrp,
            "value_at_cost": round(s.quantity * b.cost_price, 2),
            "_expiry": b.expiry_date,
        })
    return out


def group_by_pair(rows: list[dict]) -> dict[tuple[int, int], list[dict]]:
    g = defaultdict(list)
    for r in rows:
        g[(r["store_id"], r["medicine_id"])].append(r)
    return g


def haversine_km(lat1, lon1, lat2, lon2) -> float:
    lat1, lon1, lat2, lon2 = map(radians, (lat1, lon1, lat2, lon2))
    a = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * asin(sqrt(a))


def public(row: dict) -> dict:
    """Strip internal keys before returning a row through the API."""
    return {k: v for k, v in row.items() if not k.startswith("_")}
