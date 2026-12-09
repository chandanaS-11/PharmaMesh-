from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import Batch, Disposal, Medicine, Sale, Store
from ..services import inventory as svc
from ..services.auth import AuthContext, ensure_store_access, require_auth
from ..services.stock import public, stock_rows

router = APIRouter()


class ReceiveStock(BaseModel):
    store_id: int
    medicine_id: int
    batch_no: str = Field(min_length=1, max_length=40)
    expiry_date: date
    cost_price: float = Field(gt=0)
    mrp: float = Field(gt=0)
    quantity: int = Field(gt=0)


class DisposeStock(BaseModel):
    store_id: int
    batch_id: int
    quantity: int = Field(gt=0)
    reason: str = Field(default="Expired batch write-off", max_length=200)


class SaleItem(BaseModel):
    medicine_id: int
    quantity: int = Field(gt=0)


class SaleRequest(BaseModel):
    store_id: int
    items: list[SaleItem] = Field(min_length=1)
    rx_verified: bool = False
    rx_reference: str | None = Field(default=None, max_length=80)


@router.get("/stores", tags=["catalogue"])
def list_stores(auth: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    return [{"id": s.id, "name": s.name, "latitude": s.latitude, "longitude": s.longitude}
            for s in db.scalars(select(Store).order_by(Store.id))]


@router.get("/medicines", tags=["catalogue"])
def list_medicines(auth: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    return [{"id": m.id, "name": m.name, "category": m.category, "prescription_only": m.prescription_only}
            for m in db.scalars(select(Medicine).order_by(Medicine.name))]


@router.get("/inventory", tags=["inventory"])
def inventory(
    store_id: int | None = None,
    medicine_id: int | None = None,
    include_expired: bool = True,
    auth: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    scoped_store = ensure_store_access(auth, store_id)
    rows = stock_rows(db, config.today(), store_id=scoped_store, medicine_id=medicine_id)
    if not include_expired:
        rows = [r for r in rows if not r["expired"]]
    return [public(r) for r in rows]


@router.post("/inventory/receive", tags=["inventory"], status_code=201)
def receive(body: ReceiveStock, auth: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    ensure_store_access(auth, body.store_id)
    return svc.receive_stock(db, body.store_id, body.medicine_id, body.batch_no, body.expiry_date,
                             body.cost_price, body.mrp, body.quantity, config.today())


@router.post("/inventory/dispose", tags=["inventory"], status_code=201)
def dispose_expired(body: DisposeStock, auth: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    ensure_store_access(auth, body.store_id)
    return svc.dispose_expired_stock(
        db,
        store_id=body.store_id,
        batch_id=body.batch_id,
        quantity=body.quantity,
        reason=body.reason,
        disposed_by=auth.username,
        today=config.today(),
    )


@router.get("/inventory/disposals", tags=["inventory"])
def list_disposals(
    store_id: int | None = None,
    limit: int = Query(50, ge=1, le=200),
    auth: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    scoped_store = ensure_store_access(auth, store_id)
    rows = db.execute(
        select(Disposal, Medicine, Batch)
        .join(Medicine, Disposal.medicine_id == Medicine.id)
        .join(Batch, Disposal.batch_id == Batch.id)
        .where(Disposal.store_id == scoped_store)
        .order_by(Disposal.disposed_at.desc(), Disposal.id.desc())
        .limit(limit)
    ).all()
    return [
        {
            "id": d.id,
            "store_id": d.store_id,
            "medicine_id": d.medicine_id,
            "medicine_name": m.name,
            "batch_id": d.batch_id,
            "batch_no": b.batch_no,
            "expiry_date": b.expiry_date.isoformat(),
            "quantity": d.quantity,
            "cost_value": d.cost_value,
            "reason": d.reason,
            "disposed_by": d.disposed_by,
            "disposed_at": d.disposed_at.isoformat(),
        }
        for d, m, b in rows
    ]


@router.post("/billing/sale", tags=["billing"], status_code=201)
def bill_sale(body: SaleRequest, auth: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    """FEFO billing: sells from the earliest-expiry batch first and never sells expired stock."""
    ensure_store_access(auth, body.store_id)
    return svc.sell(
        db,
        body.store_id,
        [(i.medicine_id, i.quantity) for i in body.items],
        config.today(),
        rx_verified=body.rx_verified,
        rx_reference=body.rx_reference,
    )


@router.get("/billing/recent", tags=["billing"])
def recent_sales(
    store_id: int | None = None,
    limit: int = Query(20, ge=1, le=200),
    auth: AuthContext = Depends(require_auth),
    db: Session = Depends(get_db),
):
    scoped_store = ensure_store_access(auth, store_id)
    rows = db.execute(
        select(Sale, Medicine, Batch)
        .join(Medicine, Sale.medicine_id == Medicine.id)
        .join(Batch, Sale.batch_id == Batch.id)
        .where(Sale.store_id == scoped_store)
        .order_by(Sale.sold_at.desc(), Sale.id.desc())
        .limit(limit)
    ).all()
    return [
        {
            "id": s.id,
            "store_id": s.store_id,
            "medicine_id": s.medicine_id,
            "medicine_name": m.name,
            "batch_id": s.batch_id,
            "batch_no": b.batch_no,
            "quantity": s.quantity,
            "unit_price": s.unit_price,
            "line_total": round(s.quantity * s.unit_price, 2),
            "rx_reference": s.rx_reference,
            "sold_at": s.sold_at.isoformat(),
        }
        for s, m, b in rows
    ]
