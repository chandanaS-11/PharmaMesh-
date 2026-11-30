from datetime import date

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import Medicine, Sale, Store
from ..services import inventory as svc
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


class SaleItem(BaseModel):
    medicine_id: int
    quantity: int = Field(gt=0)


class SaleRequest(BaseModel):
    store_id: int
    items: list[SaleItem] = Field(min_length=1)


@router.get("/stores", tags=["catalogue"])
def list_stores(db: Session = Depends(get_db)):
    return [{"id": s.id, "name": s.name, "latitude": s.latitude, "longitude": s.longitude} for s in db.scalars(select(Store).order_by(Store.id))]


@router.get("/medicines", tags=["catalogue"])
def list_medicines(db: Session = Depends(get_db)):
    return [{"id": m.id, "name": m.name, "category": m.category, "prescription_only": m.prescription_only}
            for m in db.scalars(select(Medicine).order_by(Medicine.name))]


@router.get("/inventory", tags=["inventory"])
def inventory(store_id: int | None = None, medicine_id: int | None = None, include_expired: bool = True, db: Session = Depends(get_db)):
    rows = stock_rows(db, config.today(), store_id=store_id, medicine_id=medicine_id)
    if not include_expired:
        rows = [r for r in rows if not r["expired"]]
    return [public(r) for r in rows]


@router.post("/inventory/receive", tags=["inventory"], status_code=201)
def receive(body: ReceiveStock, db: Session = Depends(get_db)):
    return svc.receive_stock(db, body.store_id, body.medicine_id, body.batch_no, body.expiry_date,
                             body.cost_price, body.mrp, body.quantity, config.today())


@router.post("/billing/sale", tags=["billing"], status_code=201)
def bill_sale(body: SaleRequest, db: Session = Depends(get_db)):
    """FEFO billing: sells from the earliest-expiry batch first and never sells expired stock."""
    return svc.sell(db, body.store_id, [(i.medicine_id, i.quantity) for i in body.items], config.today())


@router.get("/billing/recent", tags=["billing"])
def recent_sales(store_id: int | None = None, limit: int = Query(20, le=200), db: Session = Depends(get_db)):
    q = select(Sale).order_by(Sale.sold_at.desc()).limit(limit)
    if store_id is not None:
        q = q.where(Sale.store_id == store_id)
    return [{"id": s.id, "store_id": s.store_id, "medicine_id": s.medicine_id, "batch_id": s.batch_id,
             "quantity": s.quantity, "unit_price": s.unit_price, "sold_at": s.sold_at.isoformat()} for s in db.scalars(q)]
