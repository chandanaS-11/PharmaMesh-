"""Tests for the rules that matter most: FEFO billing, expiry safety, transfers, risk maths."""
from datetime import date, timedelta

import pytest

from app.models import Batch, Medicine, Stock, Store
from app.services.risk import expected_unsold
from tests.conftest import auth_headers, login_client

TODAY = date(2026, 11, 17)


def make_store_med(db, n_stores=2, prescription_only=False):
    stores = [Store(name=f"S{i}", latitude=28.6 + i * 0.01, longitude=77.2) for i in range(n_stores)]
    med = Medicine(name="Test Med", category="fever", prescription_only=prescription_only)
    db.add_all(stores + [med])
    db.commit()
    return stores, med


def add_stock(db, store, med, batch_no, days_to_expiry, qty):
    b = Batch(medicine_id=med.id, batch_no=batch_no, expiry_date=TODAY + timedelta(days=days_to_expiry), cost_price=10, mrp=15)
    db.add(b)
    db.flush()
    db.add(Stock(store_id=store.id, batch_id=b.id, quantity=qty))
    db.commit()
    return b


# ---------------------------------------------------------------- FEFO billing
def test_fefo_sells_earliest_expiry_first(client, db):
    (s, _), med = make_store_med(db)
    login_client(client, db, s.id)
    add_stock(db, s, med, "LATE", 90, 10)
    add_stock(db, s, med, "EARLY", 30, 10)
    r = client.post("/billing/sale", json={"store_id": s.id, "items": [{"medicine_id": med.id, "quantity": 15}]})
    assert r.status_code == 201
    used = {l["batch_no"]: l["quantity"] for l in r.json()["lines"]}
    assert used == {"EARLY": 10, "LATE": 5}          # earliest batch emptied first


def test_expired_stock_is_never_sold(client, db):
    (s, _), med = make_store_med(db)
    login_client(client, db, s.id)
    add_stock(db, s, med, "EXPIRED", -1, 100)
    add_stock(db, s, med, "GOOD", 60, 5)
    r = client.post("/billing/sale", json={"store_id": s.id, "items": [{"medicine_id": med.id, "quantity": 6}]})
    assert r.status_code == 409 and r.json()["available"] == 5   # the 100 expired units do not count
    r = client.post("/billing/sale", json={"store_id": s.id, "items": [{"medicine_id": med.id, "quantity": 5}]})
    assert r.status_code == 201 and r.json()["lines"][0]["batch_no"] == "GOOD"


def test_sale_is_all_or_nothing(client, db):
    (s, _), med = make_store_med(db)
    login_client(client, db, s.id)
    med2 = Medicine(name="Other Med", category="pain", prescription_only=False)
    db.add(med2)
    db.flush()
    add_stock(db, s, med, "A", 60, 10)
    add_stock(db, s, med2, "B", 60, 1)
    r = client.post("/billing/sale", json={"store_id": s.id, "items": [
        {"medicine_id": med.id, "quantity": 5}, {"medicine_id": med2.id, "quantity": 3}]})
    assert r.status_code == 409
    inv = client.get("/inventory", params={"store_id": s.id}).json()
    assert sorted(x["quantity"] for x in inv) == [1, 10]        # nothing was deducted


def test_sale_updates_daily_sales_history(client, db):
    from sqlalchemy import select
    from app.models import DailySales
    (s, _), med = make_store_med(db)
    login_client(client, db, s.id)
    add_stock(db, s, med, "A", 60, 10)
    client.post("/billing/sale", json={"store_id": s.id, "items": [{"medicine_id": med.id, "quantity": 4}]})
    rows = db.scalars(select(DailySales)).all()
    assert len(rows) == 1 and rows[0].quantity == 4


# ---------------------------------------------------------------- receiving stock
def test_receive_stock_adds_and_rejects_expired(client, db):
    (s, _), med = make_store_med(db)
    login_client(client, db, s.id)
    body = {"store_id": s.id, "medicine_id": med.id, "batch_no": "N1", "expiry_date": "2027-06-01",
            "cost_price": 10, "mrp": 15, "quantity": 20}
    assert client.post("/inventory/receive", json=body).status_code == 201
    r = client.post("/inventory/receive", json=body)
    assert r.json()["quantity_now"] == 40                        # same batch -> stock increases
    body["batch_no"], body["expiry_date"] = "N2", "2026-01-01"
    assert client.post("/inventory/receive", json=body).status_code == 422   # already expired


# ---------------------------------------------------------------- transfers
def test_transfer_approval_moves_stock(client, db):
    (a, b), med = make_store_med(db)
    hdr_a = auth_headers(client, db, a.id)
    hdr_b = auth_headers(client, db, b.id)
    batch = add_stock(db, a, med, "T1", 60, 50)
    r = client.post("/mesh/transfers", json={"from_store_id": a.id, "to_store_id": b.id, "batch_id": batch.id, "quantity": 20}, headers=hdr_a)
    assert r.status_code == 201 and r.json()["status"] == "pending"
    tid = r.json()["id"]
    assert client.post(f"/mesh/transfers/{tid}/approve", headers=hdr_a).json()["status"] == "approved"
    inv_a = client.get("/inventory", headers=hdr_a).json()
    inv_b = client.get("/inventory", headers=hdr_b).json()
    assert {x["store_id"]: x["quantity"] for x in inv_a + inv_b} == {a.id: 30, b.id: 20}
    assert client.post(f"/mesh/transfers/{tid}/approve", headers=hdr_a).status_code == 409    # cannot approve twice


def test_transfer_validation(client, db):
    (a, b), med = make_store_med(db)
    login_client(client, db, a.id)
    batch = add_stock(db, a, med, "T1", 60, 10)
    too_many = {"from_store_id": a.id, "to_store_id": b.id, "batch_id": batch.id, "quantity": 11}
    assert client.post("/mesh/transfers", json=too_many).status_code == 409
    same = {"from_store_id": a.id, "to_store_id": a.id, "batch_id": batch.id, "quantity": 1}
    assert client.post("/mesh/transfers", json=same).status_code == 422


def test_rejected_transfer_changes_nothing(client, db):
    (a, b), med = make_store_med(db)
    login_client(client, db, a.id)
    batch = add_stock(db, a, med, "T1", 60, 10)
    t = client.post("/mesh/transfers", json={"from_store_id": a.id, "to_store_id": b.id, "batch_id": batch.id, "quantity": 5}).json()
    assert client.post(f"/mesh/transfers/{t['id']}/reject").json()["status"] == "rejected"
    assert [x["quantity"] for x in client.get("/inventory").json()] == [10]


# ---------------------------------------------------------------- expiry risk maths
def test_expected_unsold_single_batch():
    # 100 units, expires in 10 days, sells 2/day for 11 days (today..expiry day) -> 22 sold, 78 unsold
    r = expected_unsold([{"batch_id": 1, "qty": 100, "expiry": TODAY + timedelta(days=10)}], 2.0, TODAY)
    assert r[1] == pytest.approx(78)


def test_expected_unsold_fefo_two_batches():
    batches = [{"batch_id": 1, "qty": 30, "expiry": TODAY + timedelta(days=9)},      # 10 days x 2 = 20 sold -> 10 left
               {"batch_id": 2, "qty": 1000, "expiry": TODAY + timedelta(days=200)}]  # then 191 days x 2 = 382 sold -> 618 left
    r = expected_unsold(batches, 2.0, TODAY)
    assert r[1] == pytest.approx(10) and r[2] == pytest.approx(618)


def test_later_batch_sells_out_when_demand_is_high_enough():
    batches = [{"batch_id": 1, "qty": 30, "expiry": TODAY + timedelta(days=9)},
               {"batch_id": 2, "qty": 100, "expiry": TODAY + timedelta(days=200)}]
    assert expected_unsold(batches, 2.0, TODAY)[2] == 0


def test_no_risk_when_demand_is_high():
    r = expected_unsold([{"batch_id": 1, "qty": 20, "expiry": TODAY + timedelta(days=30)}], 5.0, TODAY)
    assert r[1] == 0
