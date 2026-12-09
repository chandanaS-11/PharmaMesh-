from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import Batch, Medicine, Store, Transfer
from ..services import inventory as svc
from ..services import mesh as mesh_svc
from ..services.auth import AuthContext, require_auth

router = APIRouter(prefix="/mesh", tags=["mesh"])


class TransferRequest(BaseModel):
    from_store_id: int
    to_store_id: int
    batch_id: int
    quantity: int = Field(gt=0)
    note: str | None = Field(default=None, max_length=300)


def _out(t: Transfer, db: Session) -> dict:
    b = db.get(Batch, t.batch_id)
    from_s = db.get(Store, t.from_store_id)
    to_s = db.get(Store, t.to_store_id)
    med = db.get(Medicine, b.medicine_id) if b else None
    return {
        "id": t.id, "status": t.status, "quantity": t.quantity, "note": t.note,
        "from_store_id": t.from_store_id, "from_store_name": from_s.name if from_s else "",
        "to_store_id": t.to_store_id, "to_store_name": to_s.name if to_s else "",
        "batch_id": t.batch_id, "batch_no": b.batch_no if b else "",
        "expiry_date": b.expiry_date.isoformat() if b else "",
        "medicine_id": b.medicine_id if b else None,
        "medicine_name": med.name if med else "",
        "value_at_cost": round(t.quantity * b.cost_price, 2) if b else 0.0,
        "created_at": t.created_at.isoformat(),
        "decided_at": t.decided_at.isoformat() if t.decided_at else None,
    }


@router.get("/recommendations")
def recommendations(auth: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    """Suggested transfers involving the logged-in store."""
    res = mesh_svc.recommend_transfers(db, config.today(), store_id=auth.store.id)
    if res is None:
        raise HTTPException(422, "Not enough sales history to forecast demand (need at least 60 days).")
    return res


@router.post("/transfers", status_code=201)
def create_transfer(body: TransferRequest, auth: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    if auth.store.id not in (body.from_store_id, body.to_store_id):
        raise HTTPException(403, "Access denied: transfers must involve your logged-in store.")
    t = svc.create_transfer(db, body.from_store_id, body.to_store_id, body.batch_id, body.quantity, config.today(), body.note)
    return _out(t, db)


@router.get("/transfers")
def list_transfers(status: str | None = None, auth: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    q = (
        select(Transfer)
        .where(or_(Transfer.from_store_id == auth.store.id, Transfer.to_store_id == auth.store.id))
        .order_by(Transfer.created_at.desc(), Transfer.id.desc())
    )
    if status:
        q = q.where(Transfer.status == status)
    return [_out(t, db) for t in db.scalars(q)]


@router.post("/transfers/{transfer_id}/approve")
def approve(transfer_id: int, auth: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    t = db.get(Transfer, transfer_id)
    if t is None:
        raise HTTPException(404, "Transfer not found")
    if t.from_store_id != auth.store.id:
        raise HTTPException(403, "Access denied: only the source store can approve releasing its stock.")
    return _out(svc.decide_transfer(db, transfer_id, True, config.today()), db)


@router.post("/transfers/{transfer_id}/reject")
def reject(transfer_id: int, auth: AuthContext = Depends(require_auth), db: Session = Depends(get_db)):
    t = db.get(Transfer, transfer_id)
    if t is None:
        raise HTTPException(404, "Transfer not found")
    if auth.store.id not in (t.from_store_id, t.to_store_id):
        raise HTTPException(403, "Access denied: transfer does not belong to your store.")
    return _out(svc.decide_transfer(db, transfer_id, False, config.today()), db)
