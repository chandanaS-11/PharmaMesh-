"""Receiving stock, FEFO billing and store-to-store transfers."""
from datetime import date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Batch, DailySales, Medicine, Sale, Stock, Store, Transfer


class BusinessError(Exception):
    """A rule was broken (not enough stock, expired batch, ...). The API turns this into HTTP 4xx."""
    def __init__(self, message: str, status: int = 409, detail: dict | None = None):
        super().__init__(message)
        self.message, self.status, self.detail = message, status, detail or {}


# ---------------------------------------------------------------- receiving stock
def receive_stock(db: Session, store_id: int, medicine_id: int, batch_no: str, expiry_date: date,
                  cost_price: float, mrp: float, quantity: int, today: date) -> dict:
    if quantity <= 0:
        raise BusinessError("Quantity must be positive", 422)
    if expiry_date < today:
        raise BusinessError("Cannot receive an already expired batch", 422)
    if db.get(Store, store_id) is None:
        raise BusinessError("Store not found", 404)
    if db.get(Medicine, medicine_id) is None:
        raise BusinessError("Medicine not found", 404)
    batch = db.scalar(select(Batch).where(Batch.medicine_id == medicine_id, Batch.batch_no == batch_no))
    if batch is None:
        batch = Batch(medicine_id=medicine_id, batch_no=batch_no, expiry_date=expiry_date, cost_price=cost_price, mrp=mrp)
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
    return {"store_id": store_id, "batch_id": batch.id, "batch_no": batch_no, "quantity_now": stock.quantity}


# ---------------------------------------------------------------- billing (FEFO)
def sell(db: Session, store_id: int, items: list[tuple[int, int]], today: date, now: datetime | None = None) -> dict:
    """Bill a sale. For each medicine, sell from the batch that expires first (FEFO).

    All-or-nothing: if any item cannot be fully served, nothing is sold.
    """
    now = now or datetime.now()
    if db.get(Store, store_id) is None:
        raise BusinessError("Store not found", 404)
    wanted: dict[int, int] = {}
    for med_id, qty in items:                      # merge duplicate lines
        if qty <= 0:
            raise BusinessError("Quantity must be positive", 422)
        wanted[med_id] = wanted.get(med_id, 0) + qty

    plan = []                                       # (stock row, batch, units, medicine id)
    for med_id, qty in wanted.items():
        med = db.get(Medicine, med_id)
        if med is None:
            raise BusinessError(f"Medicine {med_id} not found", 404)
        rows = db.execute(
            select(Stock, Batch).join(Batch, Stock.batch_id == Batch.id)
            .where(Stock.store_id == store_id, Batch.medicine_id == med_id,
                   Stock.quantity > 0, Batch.expiry_date >= today)      # expired stock is never sold
            .order_by(Batch.expiry_date, Batch.id)                      # earliest expiry first
        ).all()
        available = sum(s.quantity for s, _ in rows)
        if available < qty:
            raise BusinessError(f"Not enough sellable stock for {med.name}", 409,
                                {"medicine_id": med_id, "requested": qty, "available": available})
        left = qty
        for s, b in rows:
            if left == 0:
                break
            take = min(s.quantity, left)
            plan.append((s, b, take, med_id))
            left -= take

    lines = []
    for s, b, take, med_id in plan:
        s.quantity -= take
        db.add(Sale(store_id=store_id, medicine_id=med_id, batch_id=b.id, quantity=take, unit_price=b.mrp, sold_at=now))
        lines.append({"medicine_id": med_id, "batch_id": b.id, "batch_no": b.batch_no,
                      "expiry_date": b.expiry_date.isoformat(), "quantity": take,
                      "unit_price": b.mrp, "line_total": round(take * b.mrp, 2)})
    for med_id, qty in wanted.items():              # keep ML history up to date
        row = db.scalar(select(DailySales).where(DailySales.store_id == store_id, DailySales.medicine_id == med_id,
                                                 DailySales.date == now.date()))
        if row is None:
            db.add(DailySales(store_id=store_id, medicine_id=med_id, date=now.date(), quantity=qty))
        else:
            row.quantity += qty
    db.commit()
    return {"store_id": store_id, "lines": lines, "total": round(sum(l["line_total"] for l in lines), 2)}


# ---------------------------------------------------------------- transfers (mesh)
def create_transfer(db: Session, from_store_id: int, to_store_id: int, batch_id: int, quantity: int,
                    today: date, note: str | None = None) -> Transfer:
    if from_store_id == to_store_id:
        raise BusinessError("Source and destination store must differ", 422)
    if quantity <= 0:
        raise BusinessError("Quantity must be positive", 422)
    batch = db.get(Batch, batch_id)
    if batch is None:
        raise BusinessError("Batch not found", 404)
    if batch.expiry_date < today:
        raise BusinessError("Cannot transfer an expired batch", 409)
    stock = db.scalar(select(Stock).where(Stock.store_id == from_store_id, Stock.batch_id == batch_id))
    if stock is None or stock.quantity < quantity:
        raise BusinessError("Source store does not hold enough of this batch", 409,
                            {"available": stock.quantity if stock else 0})
    t = Transfer(from_store_id=from_store_id, to_store_id=to_store_id, batch_id=batch_id, quantity=quantity,
                 status="pending", created_at=datetime.now(), note=note)
    db.add(t)
    db.commit()
    return t


def decide_transfer(db: Session, transfer_id: int, approve: bool, today: date) -> Transfer:
    t = db.get(Transfer, transfer_id)
    if t is None:
        raise BusinessError("Transfer not found", 404)
    if t.status != "pending":
        raise BusinessError(f"Transfer is already {t.status}", 409)
    if approve:
        batch = db.get(Batch, t.batch_id)
        if batch.expiry_date < today:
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
    t.decided_at = datetime.now()
    db.commit()
    return t
