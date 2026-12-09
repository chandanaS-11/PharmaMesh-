"""Tests that need sales history: forecasting, alerts, reorder, mesh recommendations, anomalies."""
from datetime import date, timedelta

import numpy as np

from app.models import Batch, DailySales, Medicine, Stock, Store
from app.seed import generate
from tests.conftest import login_client

TODAY = date(2026, 11, 17)


def seeded(db, days=200):
    generate(db, TODAY, days=days, seed=7)


def test_forecast_shape_and_non_negative(client, db):
    seeded(db)
    login_client(client, db, 1)
    r = client.get("/forecast/1/1")
    assert r.status_code == 200
    f = r.json()["forecast"]
    assert len(f) == 14 and f[0]["date"] == TODAY.isoformat()
    assert all(x["yhat"] >= 0 and x["lower"] >= 0 and x["upper"] >= x["yhat"] for x in f)


def test_forecast_unknown_series_404(client, db):
    seeded(db)
    login_client(client, db, 1)
    assert client.get("/forecast/1/999").status_code == 404


def test_forecast_needs_history(client, db):
    s = Store(name="S", latitude=0, longitude=0)
    m = Medicine(name="M", category="x")
    db.add_all([s, m])
    db.commit()
    login_client(client, db, s.id)
    assert client.get("/forecast/1/1").status_code == 404
    assert client.get("/forecast/evaluation").status_code == 422


def test_xgboost_beats_naive_seasonal_baseline(client, db):
    seeded(db, days=365)
    login_client(client, db, 1)
    m = {r["model"]: r for r in client.get("/forecast/evaluation").json()["metrics"]}
    assert m["xgboost"]["wape"] < m["seasonal_naive_7"]["wape"]
    assert m["xgboost"]["wape"] <= m["moving_average_14"]["wape"] * 1.05    # at least on par with the best simple baseline


def test_alerts_cover_expired_and_near_expiry(client, db):
    seeded(db)
    login_client(client, db, 1)
    a = client.get("/alerts").json()
    types = {x["type"] for x in a["alerts"]}
    assert {"expired", "near_expiry"} <= types
    assert all(x["severity"] in {"critical", "high", "medium", "low"} for x in a["alerts"])
    only = client.get("/alerts", params={"store_id": 1}).json()["alerts"]
    assert only and all(x["store_id"] == 1 for x in only)


def test_dashboard_summary(client, db):
    seeded(db)
    login_client(client, db, 1)
    d = client.get("/dashboard/summary").json()
    assert d["stores"] == 1 and d["medicines"] == 24 and d["total_units"] > 0
    assert d["alerts_total"] == sum(d["alerts_by_type"].values())


def test_dashboard_sales_trend_aggregates_and_zero_fills_days(client, db):
    from app.models import DailySales

    stores = [Store(name=f"S{i}", latitude=0, longitude=0) for i in range(2)]
    med = Medicine(name="Trend Med", category="x")
    db.add_all([*stores, med])
    db.flush()
    db.add_all([
        DailySales(store_id=stores[0].id, medicine_id=med.id, date=TODAY - timedelta(days=2), quantity=3),
        DailySales(store_id=stores[1].id, medicine_id=med.id, date=TODAY - timedelta(days=2), quantity=4),
        DailySales(store_id=stores[0].id, medicine_id=med.id, date=TODAY, quantity=2),
    ])
    db.commit()
    login_client(client, db, stores[0].id)

    response = client.get("/dashboard/sales-trend", params={"days": 3})

    assert response.status_code == 200
    assert response.json() == [
        {"date": (TODAY - timedelta(days=2)).isoformat(), "units": 3},
        {"date": (TODAY - timedelta(days=1)).isoformat(), "units": 0},
        {"date": TODAY.isoformat(), "units": 2},
    ]


def test_reorder_suggestions_are_sensible(client, db):
    seeded(db)
    login_client(client, db, 1)
    r = client.get("/reorder").json()["suggestions"]
    assert r and all(x["suggested_order_qty"] >= 1 and x["usable_stock"] <= x["reorder_point"] for x in r)


def build_mesh_scenario(db):
    """Store 1 has far too much of a medicine that will expire; store 2 has none. Both sell 5/day."""
    s1, s2 = Store(name="Surplus", latitude=28.60, longitude=77.20), Store(name="Short", latitude=28.62, longitude=77.21)
    med = Medicine(name="Scenario Med", category="chronic")
    db.add_all([s1, s2, med])
    db.flush()
    rng = np.random.default_rng(1)
    for s in (s1, s2):
        for i in range(120, 0, -1):
            db.add(DailySales(store_id=s.id, medicine_id=med.id, date=TODAY - timedelta(days=i), quantity=int(rng.poisson(5))))
    b = Batch(medicine_id=med.id, batch_no="BIG", expiry_date=TODAY + timedelta(days=45), cost_price=10, mrp=15)
    db.add(b)
    db.flush()
    db.add(Stock(store_id=s1.id, batch_id=b.id, quantity=400))   # 400 units but only ~230 sellable in 46 days
    db.commit()
    return s1, s2, b


def test_mesh_recommends_surplus_to_short_store(client, db):
    s1, s2, b = build_mesh_scenario(db)
    login_client(client, db, s1.id)
    r = client.get("/mesh/recommendations").json()["recommendations"]
    assert len(r) == 1
    rec = r[0]
    assert rec["from_store_id"] == s1.id and rec["to_store_id"] == s2.id and rec["batch_id"] == b.id
    assert 1 <= rec["quantity"] <= 400
    assert rec["quantity"] <= 5.5 * 44 + 20          # receiver can only sell what it can before expiry


def test_mesh_recommendation_can_be_executed(client, db):
    s1, s2, b = build_mesh_scenario(db)
    login_client(client, db, s1.id)
    rec = client.get("/mesh/recommendations").json()["recommendations"][0]
    t = client.post("/mesh/transfers", json={"from_store_id": rec["from_store_id"], "to_store_id": rec["to_store_id"],
                                              "batch_id": rec["batch_id"], "quantity": rec["quantity"]}).json()
    assert client.post(f"/mesh/transfers/{t['id']}/approve").status_code == 200
    # once the transfer is done, the same transfer must no longer be recommended at full size
    after = client.get("/mesh/recommendations").json()["recommendations"]
    assert all(r["quantity"] < rec["quantity"] for r in after)


def test_anomaly_detection_finds_injected_spike(client, db):
    s, med = Store(name="S", latitude=0, longitude=0), Medicine(name="M", category="x")
    db.add_all([s, med])
    db.flush()
    rng = np.random.default_rng(3)
    for i in range(120, 0, -1):
        q = int(rng.poisson(10))
        if i == 20:
            q = 80
        db.add(DailySales(store_id=s.id, medicine_id=med.id, date=TODAY - timedelta(days=i), quantity=q))
    db.commit()
    login_client(client, db, s.id)
    found = client.get("/anomalies").json()["anomalies"]
    assert any(a["date"] == (TODAY - timedelta(days=20)).isoformat() and a["kind"] == "spike" for a in found)


def test_anomaly_detection_finds_zero_streak(client, db):
    s, med = Store(name="S", latitude=0, longitude=0), Medicine(name="M", category="x")
    db.add_all([s, med])
    db.flush()
    rng = np.random.default_rng(4)
    for i in range(120, 0, -1):
        q = 0 if i in (30, 29, 28) else int(rng.poisson(10))
        if q:
            db.add(DailySales(store_id=s.id, medicine_id=med.id, date=TODAY - timedelta(days=i), quantity=q))
    db.commit()
    login_client(client, db, s.id)
    found = client.get("/anomalies").json()["anomalies"]
    assert any(a["kind"] == "zero_streak" and a["days"] == 3 for a in found)
