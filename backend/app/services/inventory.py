"""Receiving stock, expired disposal, FEFO billing and store-to-store transfers."""
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..database import begin_write
from ..models import Batch, DailySales, Disposal, Medicine, Sale, Stock, Store, Transfer
from .stock import pending_reserved_map


class BusinessError(Exception):
    """A rule was broken (not enough stock, expired batch, ...). The API turns this into HTTP 4xx."""
    def __init__(self, message: str, status: int = 409, detail: dict | None = None):
        super().__init__(message)
        self.message, self.status, self.detail = message, status, detail or {}


def _now_on(today: date, now: datetime | None = None) -> datetime:
    return now or datetime.combine(today, datetime.now().time())


# ---------------------------------------------------------------- receiving stock
def receive_stock(db: Session, store_id: int, medicine_id: int, batch_no: str, expiry_date: date,
                  cost_price: float, mrp: float, quantity: int, today: date) -> dict:
    if quantity <= 0:
        raise BusinessError("Quantity must be positive", 422)
    if cost_price <= 0 or mrp <= 0:
        raise BusinessError("Cost price and MRP must be positive", 422)
    if mrp < cost_price:
        raise BusinessError("MRP cannot be lower than cost price", 422)
    if expiry_date < today:
        raise BusinessError("Cannot receive an already expired batch", 422)
    if db.get(Store, store_id) is None:
        raise BusinessError("Store not found", 404)
    if db.get(Medicine, medicine_id) is None:
        raise BusinessError("Medicine not found", 404)
    clean_batch = batch_no.strip()
    if not clean_batch:
        raise BusinessError("Batch number cannot be empty", 422)
    batch = db.scalar(select(Batch).where(Batch.medicine_id == medicine_id, Batch.batch_no == clean_batch))
    if batch is None:
        batch = Batch(medicine_id=medicine_id, batch_no=clean_batch, expiry_date=expiry_date, cost_price=cost_price, mrp=mrp)
        db.add(batch)
        db.flush()
    elif batch.expiry_date != expiry_date:
        raise BusinessError("This batch number already exists with a different expiry date", 409)
    stock = db.scalar(select(Stock).where(Stock.store_id == store_id, Stock.batch_id == batch.id))
    if stock is None:
        stock = Stock(store_id=store_id, batch_id=batch.id, quantity=0)
        db.add(stock)
    stock.quantity += quantity
    db.commit()
    return {"store_id": store_id, "batch_id": batch.id, "batch_no": clean_batch, "quantity_now": stock.quantity}


# ---------------------------------------------------------------- expired stock disposal
def dispose_expired_stock(
    db: Session,
    store_id: int,
    batch_id: int,
    quantity: int,
    reason: str,
    disposed_by: str,
    today: date,
    now: datetime | None = None,
) -> dict:
    """Write off expired stock from a store's shelf and record an audit trail."""
    if quantity <= 0:
        raise BusinessError("Disposal quantity must be positive", 422)
    begin_write(db)
    ts = _now_on(today, now)
    if db.get(Store, store_id) is None:
        raise BusinessError("Store not found", 404)
    batch = db.get(Batch, batch_id)
    if batch is None:
        raise BusinessError("Batch not found", 404)
    if batch.expiry_date >= today:
        raise BusinessError("Only expired batches can be written off via expired disposal", 422)
    stock = db.scalar(select(Stock).where(Stock.store_id == store_id, Stock.batch_id == batch_id))
    if stock is None or stock.quantity < quantity:
        raise BusinessError("Not enough expired stock in this batch to dispose", 409,
                            {"available": stock.quantity if stock else 0})
    reserved = pending_reserved_map(db, store_id=store_id).get((store_id, batch_id), 0)
    if stock.quantity - reserved < quantity:
        raise BusinessError("Cannot dispose stock reserved by a pending transfer; reject the transfer first", 409)

    med = db.get(Medicine, batch.medicine_id)
    cost_val = round(quantity * batch.cost_price, 2)
    stock.quantity -= quantity
    entry = Disposal(
        store_id=store_id,
        medicine_id=batch.medicine_id,
        batch_id=batch.id,
        quantity=quantity,
        cost_value=cost_val,
        reason=(reason or "").strip() or "Expired batch write-off",
        disposed_by=disposed_by,
        disposed_at=ts,
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)
    return {
        "id": entry.id,
        "store_id": store_id,
        "medicine_id": batch.medicine_id,
        "medicine_name": med.name if med else "",
        "batch_id": batch.id,
        "batch_no": batch.batch_no,
        "expiry_date": batch.expiry_date.isoformat(),
        "quantity": entry.quantity,
        "quantity_now": stock.quantity,
        "cost_value": entry.cost_value,
        "reason": entry.reason,
        "disposed_by": entry.disposed_by,
        "disposed_at": entry.disposed_at.isoformat(),
    }


# ---------------------------------------------------------------- billing (FEFO)
def sell(
    db: Session,
    store_id: int,
    items: list[tuple[int, int]],
    today: date,
    now: datetime | None = None,
    rx_verified: bool = False,
    rx_reference: str | None = None,
) -> dict:
    """Bill a sale. For each medicine, sell from the batch that expires first (FEFO).

    All-or-nothing: if any item cannot be fully served, nothing is sold.
    Respects pending outgoing transfer reservations and enforces prescription verification.
    """
    begin_write(db)
    ts = _now_on(today, now)
    if db.get(Store, store_id) is None:
        raise BusinessError("Store not found", 404)
    wanted: dict[int, int] = {}
    for med_id, qty in items:                      # merge duplicate lines
        if qty <= 0:
            raise BusinessError("Quantity must be positive", 422)
        wanted[med_id] = wanted.get(med_id, 0) + qty

    reserved_map = pending_reserved_map(db, store_id=store_id)
    plan = []                                       # (stock row, batch, units, medicine id)
    rx_meds: list[str] = []
    for med_id, qty in wanted.items():
        med = db.get(Medicine, med_id)
        if med is None:
            raise BusinessError(f"Medicine {med_id} not found", 404)
        if med.prescription_only:
            rx_meds.append(med.name)
        rows = db.execute(
            select(Stock, Batch).join(Batch, Stock.batch_id == Batch.id)
            .where(Stock.store_id == store_id, Batch.medicine_id == med_id,
                   Stock.quantity > 0, Batch.expiry_date >= today)      # expired stock is never sold
            .order_by(Batch.expiry_date, Batch.id)                      # earliest expiry first
        ).all()
        sellable_rows = []
        for s, b in rows:
            unreserved = max(0, s.quantity - reserved_map.get((store_id, b.id), 0))
            if unreserved > 0:
                sellable_rows.append((s, b, unreserved))
        available = sum(u for _, _, u in sellable_rows)
        if available < qty:
            raise BusinessError(f"Not enough sellable stock for {med.name}", 409,
                                {"medicine_id": med_id, "requested": qty, "available": available})
        left = qty
        for s, b, unreserved in sellable_rows:
            if left == 0:
                break
            take = min(unreserved, left)
            plan.append((s, b, take, med_id))
            left -= take

    clean_rx_ref = (rx_reference or "").strip() or None
    if rx_meds and (not rx_verified or not clean_rx_ref):
        raise BusinessError(
            f"Prescription verification and reference number required for: {', '.join(rx_meds)}",
            422,
            {"prescription_required": rx_meds},
        )

    lines = []
    for s, b, take, med_id in plan:
        s.quantity -= take
        db.add(Sale(store_id=store_id, medicine_id=med_id, batch_id=b.id, quantity=take,
                    unit_price=b.mrp, sold_at=ts, rx_reference=clean_rx_ref if rx_meds else None))
        lines.append({"medicine_id": med_id, "batch_id": b.id, "batch_no": b.batch_no,
                      "expiry_date": b.expiry_date.isoformat(), "quantity": take,
                      "unit_price": b.mrp, "line_total": round(take * b.mrp, 2)})
    for med_id, qty in wanted.items():              # keep ML history up to date
        row = db.scalar(select(DailySales).where(DailySales.store_id == store_id, DailySales.medicine_id == med_id,
                                                 DailySales.date == ts.date()))
        if row is None:
            db.add(DailySales(store_id=store_id, medicine_id=med_id, date=ts.date(), quantity=qty))
        else:
            row.quantity += qty
    db.commit()
    return {
        "store_id": store_id,
        "rx_reference": clean_rx_ref if rx_meds else None,
        "lines": lines,
        "total": round(sum(l["line_total"] for l in lines), 2),
    }


# ---------------------------------------------------------------- transfers (mesh)
def create_transfer(db: Session, from_store_id: int, to_store_id: int, batch_id: int, quantity: int,
                    today: date, note: str | None = None, now: datetime | None = None) -> Transfer:
    if from_store_id == to_store_id:
        raise BusinessError("Source and destination store must differ", 422)
    if quantity <= 0:
        raise BusinessError("Quantity must be positive", 422)
    begin_write(db)
    if db.get(Store, from_store_id) is None:
        raise BusinessError("Source store not found", 404)
    if db.get(Store, to_store_id) is None:
        raise BusinessError("Destination store not found", 404)
    batch = db.get(Batch, batch_id)
    if batch is None:
        raise BusinessError("Batch not found", 404)
    if batch.expiry_date < today:
        raise BusinessError("Cannot transfer an expired batch", 409)
    duplicate = db.scalar(
        select(Transfer).where(
            Transfer.from_store_id == from_store_id,
            Transfer.to_store_id == to_store_id,
            Transfer.batch_id == batch_id,
            Transfer.status == "pending",
        )
    )
    if duplicate is not None:
        raise BusinessError("A pending transfer request already exists for this batch and destination store", 409,
                            {"existing_transfer_id": duplicate.id})
    stock = db.scalar(select(Stock).where(Stock.store_id == from_store_id, Stock.batch_id == batch_id))
    reserved = pending_reserved_map(db, store_id=from_store_id).get((from_store_id, batch_id), 0)
    on_hand = stock.quantity if stock else 0
    available = max(0, on_hand - reserved)
    if available < quantity:
        raise BusinessError(
            "Source store does not hold enough unreserved stock of this batch",
            409,
            {"available": available, "on_hand": on_hand, "reserved": reserved},
        )
    t = Transfer(from_store_id=from_store_id, to_store_id=to_store_id, batch_id=batch_id, quantity=quantity,
                 status="pending", created_at=_now_on(today, now), note=note)
    db.add(t)
    db.commit()
    return t


def decide_transfer(db: Session, transfer_id: int, approve: bool, today: date, now: datetime | None = None) -> Transfer:
    begin_write(db)
    t = db.get(Transfer, transfer_id)
    if t is None:
        raise BusinessError("Transfer not found", 404)
    if t.status != "pending":
        raise BusinessError(f"Transfer is already {t.status}", 409)
    if approve:
        batch = db.get(Batch, t.batch_id)
        if batch is None or batch.expiry_date < today:
            raise BusinessError("Batch has expired; transfer cannot be approved", 409)
        src = db.scalar(select(Stock).where(Stock.store_id == t.from_store_id, Stock.batch_id == t.batch_id))
        if src is None or src.quantity < t.quantity:
            raise BusinessError("Source store no longer holds enough stock", 409)
        dst = db.scalar(select(Stock).where(Stock.store_id == t.to_store_id, Stock.batch_id == t.batch_id))
        if dst is None:
            dst = Stock(store_id=t.to_store_id, batch_id=t.batch_id, quantity=0)
            db.add(dst)
        src.quantity -= t.quantity
        dst.quantity += t.quantity
        t.status = "approved"
    else:
        t.status = "rejected"
    t.decided_at = _now_on(today, now)
    db.commit()
    return t
