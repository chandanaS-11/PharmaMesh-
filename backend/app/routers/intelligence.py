from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from .. import config
from ..database import get_db
from ..services import alerts as alerts_svc
from ..services import anomaly as anomaly_svc
from ..services import dashboard as dash_svc
from ..services import forecasting as fc_svc
from ..services import reorder as reorder_svc

router = APIRouter()
NO_MODEL = "Not enough sales history to train the forecasting model (need at least 60 days)."


@router.get("/dashboard/summary", tags=["dashboard"])
def dashboard(db: Session = Depends(get_db)):
    return dash_svc.summary(db, config.today())


@router.get("/dashboard/sales-trend", tags=["dashboard"])
def dashboard_sales_trend(days: int = Query(60, ge=1, le=365), db: Session = Depends(get_db)):
    return dash_svc.sales_trend(db, config.today(), days)


@router.get("/alerts", tags=["alerts"])
def alerts(store_id: int | None = None, type: str | None = None, db: Session = Depends(get_db)):
    items = alerts_svc.generate_alerts(db, config.today(), store_id=store_id)
    if type:
        items = [a for a in items if a["type"] == type]
    return {"count": len(items), "alerts": items}


@router.get("/forecast/evaluation", tags=["forecast"])
def forecast_evaluation(db: Session = Depends(get_db)):
    """Compare XGBoost with two simple baselines on held-out recent days."""
    res = fc_svc.evaluate(db, config.today())
    if res is None:
        raise HTTPException(422, NO_MODEL)
    return res


@router.post("/forecast/retrain", tags=["forecast"])
def retrain(db: Session = Depends(get_db)):
    fc_svc.reset_cache()
    model = fc_svc.get_model(db, config.today() - timedelta(days=1), force=True)
    if model is None:
        raise HTTPException(422, NO_MODEL)
    return {"status": "retrained"}


@router.get("/forecast/{store_id}/{medicine_id}", tags=["forecast"])
def forecast(store_id: int, medicine_id: int, db: Session = Depends(get_db)):
    res = fc_svc.forecast_series(db, config.today(), store_id, medicine_id)
    if res is None:
        raise HTTPException(404, "No forecast available for this store/medicine (no sales history).")
    return res


@router.get("/reorder", tags=["forecast"])
def reorder(store_id: int | None = None, db: Session = Depends(get_db)):
    res = reorder_svc.reorder_suggestions(db, config.today(), store_id=store_id)
    if res is None:
        raise HTTPException(422, NO_MODEL)
    return res


@router.get("/anomalies", tags=["anomaly"])
def anomalies(days: int = Query(90, ge=30, le=365), db: Session = Depends(get_db)):
    return anomaly_svc.detect_anomalies(db, config.today(), days=days)
