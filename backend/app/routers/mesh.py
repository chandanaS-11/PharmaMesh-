from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..models import Batch, Medicine, Store, Transfer
from ..services import inventory as svc
from ..services import mesh as mesh_svc

router = APIRouter(prefix="/mesh", tags=["mesh"])


class TransferRequest(BaseModel):
    from_store_id: int
    to_store_id: int
    batch_id: int
    quantity: int = Field(gt=0)
    note: str | None = Field(default=None, max_length=300)


def _out(t: Transfer, db: Session) -> dict:
    b = db.get(Batch, t.batch_id)
    return {"id": t.id, "status": t.status, "quantity": t.quantity, "note": t.note,
            "from_store_id": t.from_store_id, "from_store_name": db.get(Store, t.from_store_id).name,
            "to_store_id": t.to_store_id, "to_store_name": db.get(Store, t.to_store_id).name,
            "batch_id": t.batch_id, "batch_no": b.batch_no, "expiry_date": b.expiry_date.isoformat(),
            "medicine_name": db.get(Medicine, b.medicine_id).name,
            "created_at": t.created_at.isoformat(), "decided_at": t.decided_at.isoformat() if t.decided_at else None}


@router.get("/recommendations")
def recommendations(db: Session = Depends(get_db)):
    """Suggested transfers: surplus that would expire unsold -> stores that will run short."""
    res = mesh_svc.recommend_transfers(db, config.today())
    if res is None:
        raise HTTPException(422, "Not enough sales history to forecast demand (need at least 60 days).")
    return res


@router.post("/transfers", status_code=201)
def create_transfer(body: TransferRequest, db: Session = Depends(get_db)):
    t = svc.create_transfer(db, body.from_store_id, body.to_store_id, body.batch_id, body.quantity, config.today(), body.note)
    return _out(t, db)


@router.get("/transfers")
def list_transfers(status: str | None = None, db: Session = Depends(get_db)):
    q = select(Transfer).order_by(Transfer.created_at.desc())
    if status:
        q = q.where(Transfer.status == status)
    return [_out(t, db) for t in db.scalars(q)]


@router.post("/transfers/{transfer_id}/approve")
def approve(transfer_id: int, db: Session = Depends(get_db)):
    return _out(svc.decide_transfer(db, transfer_id, True, config.today()), db)


@router.post("/transfers/{transfer_id}/reject")
def reject(transfer_id: int, db: Session = Depends(get_db)):
    return _out(svc.decide_transfer(db, transfer_id, False, config.today()), db)
