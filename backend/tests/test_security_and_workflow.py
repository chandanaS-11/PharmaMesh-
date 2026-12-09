"""Tests for store authentication, store isolation, disposal, Rx checks, reservations, and model caching."""
from datetime import date, timedelta

from app.config import model_cache_dir
from app.models import Batch, DailySales, Disposal, Medicine, Stock, Store
from app.services import forecasting as fc_svc
from app.services.auth import upsert_store_account
from tests.conftest import auth_headers, login_client

TODAY = date(2026, 11, 17)


def _setup_two_stores(db, rx=False):
    s1 = Store(name="PharmaMesh Store 1 - Central", latitude=28.63, longitude=77.22)
    s2 = Store(name="PharmaMesh Store 2 - North", latitude=28.70, longitude=77.15)
    s3 = Store(name="PharmaMesh Store 3 - South", latitude=28.53, longitude=77.21)
    med = Medicine(name="Azithromycin 500mg Tab" if rx else "Paracetamol 500mg Tab",
                   category="antibiotic" if rx else "fever", prescription_only=rx)
    db.add_all([s1, s2, s3, med])
    db.commit()
    return s1, s2, s3, med


def _add_batch(db, store, med, batch_no, days_to_expiry, qty):
    b = Batch(medicine_id=med.id, batch_no=batch_no, expiry_date=TODAY + timedelta(days=days_to_expiry),
              cost_price=20.0, mrp=30.0)
    db.add(b)
    db.flush()
    db.add(Stock(store_id=store.id, batch_id=b.id, quantity=qty))
    db.commit()
    return b


# ---------------------------------------------------------------- authentication & store isolation
def test_protected_endpoints_require_login(client, db):
    s1, *_ = _setup_two_stores(db)
    assert client.get("/auth/stores").status_code == 200
    for path in ["/inventory", "/dashboard/summary", "/alerts", "/reorder", "/anomalies", "/mesh/transfers", f"/forecast/{s1.id}/1"]:
        assert client.get(path).status_code == 401
    assert client.post("/billing/sale", json={"store_id": s1.id, "items": [{"medicine_id": 1, "quantity": 1}]}).status_code == 401


def test_login_logout_and_invalid_credentials(client, db):
    s1, s2, *_ = _setup_two_stores(db)
    upsert_store_account(db, s1.id, "central", "StrongPass1!")
    # Wrong password
    r = client.post("/auth/login", json={"store_id": s1.id, "username": "central", "password": "wrong"})
    assert r.status_code == 401
    # Wrong store selected for valid username
    r = client.post("/auth/login", json={"store_id": s2.id, "username": "central", "password": "StrongPass1!"})
    assert r.status_code == 401
    # Valid login
    r = client.post("/auth/login", json={"store_id": s1.id, "username": "central", "password": "StrongPass1!"})
    assert r.status_code == 200
    token = r.json()["token"]
    assert r.json()["store"]["id"] == s1.id
    hdr = {"Authorization": f"Bearer {token}"}
    assert client.get("/auth/me", headers=hdr).status_code == 200
    # Logout revokes session
    assert client.post("/auth/logout", headers=hdr).status_code == 200
    assert client.get("/auth/me", headers=hdr).status_code == 401


def test_store_isolation_blocks_cross_store_access(client, db):
    s1, s2, s3, med = _setup_two_stores(db)
    b2 = _add_batch(db, s2, med, "S2B1", 60, 25)
    b3 = _add_batch(db, s3, med, "S3B1", 60, 25)
    hdr1 = auth_headers(client, db, s1.id)
    hdr2 = auth_headers(client, db, s2.id)

    # Store 1 cannot read or mutate Store 2 endpoints
    assert client.get("/inventory", params={"store_id": s2.id}, headers=hdr1).status_code == 403
    assert client.get("/alerts", params={"store_id": s2.id}, headers=hdr1).status_code == 403
    assert client.get("/reorder", params={"store_id": s2.id}, headers=hdr1).status_code == 403
    assert client.get(f"/forecast/{s2.id}/{med.id}", headers=hdr1).status_code == 403
    assert client.get("/billing/recent", params={"store_id": s2.id}, headers=hdr1).status_code == 403
    assert client.post("/inventory/receive", json={
        "store_id": s2.id, "medicine_id": med.id, "batch_no": "X1", "expiry_date": "2027-05-01",
        "cost_price": 10, "mrp": 15, "quantity": 5,
    }, headers=hdr1).status_code == 403
    assert client.post("/billing/sale", json={
        "store_id": s2.id, "items": [{"medicine_id": med.id, "quantity": 1}],
    }, headers=hdr1).status_code == 403

    # Transfer between Store 2 and Store 3 is invisible and unmodifiable to Store 1
    t = client.post("/mesh/transfers", json={
        "from_store_id": s2.id, "to_store_id": s3.id, "batch_id": b2.id, "quantity": 5,
    }, headers=hdr2).json()
    assert client.get("/mesh/transfers", headers=hdr1).json() == []
    assert client.post(f"/mesh/transfers/{t['id']}/approve", headers=hdr1).status_code == 403
    assert client.post(f"/mesh/transfers/{t['id']}/reject", headers=hdr1).status_code == 403

    # Destination store (Store 3) cannot approve releasing Store 2's stock, though it can reject/cancel
    hdr3 = auth_headers(client, db, s3.id)
    assert client.post(f"/mesh/transfers/{t['id']}/approve", headers=hdr3).status_code == 403
    assert b3.id != b2.id


# ---------------------------------------------------------------- expired disposal
def test_expired_stock_disposal_and_audit(client, db):
    s1, s2, _, med = _setup_two_stores(db)
    login_client(client, db, s1.id)
    expired_b = _add_batch(db, s1, med, "EXP1", -5, 12)
    live_b = _add_batch(db, s1, med, "LIVE1", 45, 10)

    # Cannot dispose live batch
    r_live = client.post("/inventory/dispose", json={"store_id": s1.id, "batch_id": live_b.id, "quantity": 2})
    assert r_live.status_code == 422

    # Cannot dispose another store's batch
    assert client.post("/inventory/dispose", json={"store_id": s2.id, "batch_id": expired_b.id, "quantity": 1}).status_code == 403

    # Dispose partial expired stock
    r_ok = client.post("/inventory/dispose", json={
        "store_id": s1.id, "batch_id": expired_b.id, "quantity": 7, "reason": "Damaged & expired on audit",
    })
    assert r_ok.status_code == 201
    assert r_ok.json()["quantity_now"] == 5
    assert r_ok.json()["cost_value"] == 140.0

    # Cannot dispose more than remaining
    assert client.post("/inventory/dispose", json={"store_id": s1.id, "batch_id": expired_b.id, "quantity": 6}).status_code == 409

    # Audit log contains the disposal
    logs = client.get("/inventory/disposals").json()
    assert len(logs) == 1
    assert logs[0]["batch_no"] == "EXP1" and logs[0]["quantity"] == 7
    assert db.query(Disposal).count() == 1


# ---------------------------------------------------------------- prescription-only billing
def test_prescription_only_billing_enforcement(client, db):
    s1, _, _, rx_med = _setup_two_stores(db, rx=True)
    login_client(client, db, s1.id)
    _add_batch(db, s1, rx_med, "RX1", 60, 10)

    # Missing Rx verification -> 422 and no stock deducted
    r_missing = client.post("/billing/sale", json={"store_id": s1.id, "items": [{"medicine_id": rx_med.id, "quantity": 2}]})
    assert r_missing.status_code == 422
    assert client.get("/inventory").json()[0]["quantity"] == 10

    # Checked rx_verified without rx_reference -> 422
    r_noref = client.post("/billing/sale", json={
        "store_id": s1.id, "items": [{"medicine_id": rx_med.id, "quantity": 2}], "rx_verified": True, "rx_reference": "  ",
    })
    assert r_noref.status_code == 422

    # Valid Rx verification -> 201 and stored on sale
    r_ok = client.post("/billing/sale", json={
        "store_id": s1.id, "items": [{"medicine_id": rx_med.id, "quantity": 2}],
        "rx_verified": True, "rx_reference": "RX-2026-8841",
    })
    assert r_ok.status_code == 201
    assert r_ok.json()["rx_reference"] == "RX-2026-8841"
    recent = client.get("/billing/recent").json()
    assert recent[0]["rx_reference"] == "RX-2026-8841"


# ---------------------------------------------------------------- transfer reservations, duplicates, invalid store
def test_pending_transfer_reserves_stock_and_prevents_duplicates(client, db):
    s1, s2, s3, med = _setup_two_stores(db)
    login_client(client, db, s1.id)
    b = _add_batch(db, s1, med, "RES1", 60, 20)

    # Invalid store id returns 404 (never 500)
    assert client.post("/mesh/transfers", json={
        "from_store_id": s1.id, "to_store_id": 9999, "batch_id": b.id, "quantity": 5,
    }).status_code == 404

    # Reserve 15 units in pending transfer to s2
    t1 = client.post("/mesh/transfers", json={
        "from_store_id": s1.id, "to_store_id": s2.id, "batch_id": b.id, "quantity": 15,
    })
    assert t1.status_code == 201

    # Duplicate pending transfer to same destination is rejected
    dup = client.post("/mesh/transfers", json={
        "from_store_id": s1.id, "to_store_id": s2.id, "batch_id": b.id, "quantity": 2,
    })
    assert dup.status_code == 409

    # Another destination cannot reserve more than remaining unreserved (5 units)
    over = client.post("/mesh/transfers", json={
        "from_store_id": s1.id, "to_store_id": s3.id, "batch_id": b.id, "quantity": 6,
    })
    assert over.status_code == 409 and over.json()["available"] == 5

    # FEFO billing cannot sell the 15 reserved units
    oversell = client.post("/billing/sale", json={"store_id": s1.id, "items": [{"medicine_id": med.id, "quantity": 6}]})
    assert oversell.status_code == 409 and oversell.json()["available"] == 5

    # Rejecting the transfer releases the reservation
    assert client.post(f"/mesh/transfers/{t1.json()['id']}/reject").status_code == 200
    sale_ok = client.post("/billing/sale", json={"store_id": s1.id, "items": [{"medicine_id": med.id, "quantity": 10}]})
    assert sale_ok.status_code == 201


# ---------------------------------------------------------------- model joblib cache & freshness
def test_model_cache_persists_with_joblib_and_invalidates_on_new_data_or_date(db):
    s1, _, _, med = _setup_two_stores(db)
    for i in range(70, 0, -1):
        db.add(DailySales(store_id=s1.id, medicine_id=med.id, date=TODAY - timedelta(days=i), quantity=5))
    db.commit()

    as_of = TODAY - timedelta(days=1)
    m1 = fc_svc.get_model(db, as_of)
    assert m1 is not None
    cache_file = model_cache_dir() / "xgb_demand.joblib"
    assert cache_file.exists()

    # Clear in-memory cache; next call loads from disk without retraining
    fc_svc._MODEL.clear()
    m2 = fc_svc.get_model(db, as_of)
    assert m2 is not None and fc_svc._MODEL["trained_until"] == as_of

    # Changing data signature invalidates cache
    row = db.query(DailySales).first()
    row.quantity += 10
    db.commit()
    sig_before = fc_svc._MODEL["data_sig"]
    m3 = fc_svc.get_model(db, as_of)
    assert m3 is not None and fc_svc._MODEL["data_sig"] != sig_before

    # Advancing as_of date invalidates trained_until check
    db.add(DailySales(store_id=s1.id, medicine_id=med.id, date=TODAY, quantity=8))
    db.commit()
    m4 = fc_svc.get_model(db, TODAY)
    assert m4 is not None and fc_svc._MODEL["trained_until"] == TODAY
