"""Synthetic data generator.

Why synthetic? Real pharmacy batch/expiry/stock data is private. This generator creates realistic multi-store data:
  * weekly pattern (busier weekends) and yearly seasonality (monsoon fever/gastro, winter cough/respiratory)
  * a different popularity level per store and medicine, plus Poisson randomness
  * a few injected anomalies (sales spikes and zero-sales streaks) so anomaly detection can be demonstrated
  * stock in 1-3 batches per medicine with different expiry dates, including deliberately low, normal and
    over-stocked situations (and a few expired batches) so alerts and store-to-store transfers have work to do
"""
import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from sqlalchemy.orm import Session

from .models import Batch, DailySales, Medicine, Stock, Store

# name, category, avg units/day per store, cost, mrp, prescription_only
MEDICINES = [
    ("Paracetamol 500mg Tab", "fever", 22, 12, 16, False), ("Ibuprofen 400mg Tab", "pain", 9, 18, 24, False),
    ("Diclofenac 50mg Tab", "pain", 6, 15, 21, False), ("Azithromycin 500mg Tab", "antibiotic", 5, 70, 95, True),
    ("Amoxicillin 500mg Cap", "antibiotic", 6, 55, 74, True), ("Cefixime 200mg Tab", "antibiotic", 4, 85, 110, True),
    ("Cetirizine 10mg Tab", "allergy", 14, 8, 12, False), ("Levocetirizine 5mg Tab", "allergy", 8, 14, 20, False),
    ("Cough Syrup 100ml", "respiratory", 11, 55, 78, False), ("Ambroxol Syrup 100ml", "respiratory", 7, 48, 65, False),
    ("Salbutamol Inhaler", "respiratory", 3, 95, 130, True), ("ORS Sachet", "gastro", 16, 8, 12, False),
    ("Pantoprazole 40mg Tab", "gastro", 12, 28, 42, False), ("Omeprazole 20mg Cap", "gastro", 8, 22, 33, False),
    ("Domperidone 10mg Tab", "gastro", 6, 15, 22, False), ("Metformin 500mg Tab", "chronic", 13, 14, 20, True),
    ("Glimepiride 2mg Tab", "chronic", 5, 30, 44, True), ("Amlodipine 5mg Tab", "chronic", 10, 10, 16, True),
    ("Telmisartan 40mg Tab", "chronic", 7, 38, 55, True), ("Atorvastatin 10mg Tab", "chronic", 9, 45, 66, True),
    ("Vitamin C 500mg Tab", "vitamin", 10, 20, 30, False), ("Vitamin D3 60000IU Cap", "vitamin", 6, 38, 55, False),
    ("Multivitamin Tab", "vitamin", 8, 40, 60, False), ("Povidone-Iodine Ointment", "topical", 4, 32, 48, False),
]
# (seasonal amplitude, day-of-year of the seasonal peak). Monsoon ~ mid-Aug (day 227), winter ~ late Dec (day 360)
SEASON = {"fever": (0.55, 227), "antibiotic": (0.35, 227), "gastro": (0.40, 215), "respiratory": (0.70, 360),
          "allergy": (0.35, 300), "vitamin": (0.20, 355), "chronic": (0.0, 0), "pain": (0.10, 360), "topical": (0.10, 227)}
STORES = [("PharmaMesh Store 1 - Central", 28.630, 77.220), ("PharmaMesh Store 2 - North", 28.700, 77.150),
          ("PharmaMesh Store 3 - South", 28.530, 77.210), ("PharmaMesh Store 4 - West", 28.610, 77.040)]
WEEKDAY = [1.00, 0.97, 0.97, 1.00, 1.05, 1.15, 0.90]   # Mon..Sun


def generate(db: Session, today: date, days: int = 365, seed: int = 42, out_dir: Path | None = None) -> dict:
    rng = np.random.default_rng(seed)
    stores = [Store(name=n, latitude=la, longitude=lo) for n, la, lo in STORES]
    meds = [Medicine(name=n, category=c, prescription_only=rx) for n, c, _, _, _, rx in MEDICINES]
    db.add_all(stores + meds)
    db.flush()

    # ---------------- sales history (up to yesterday)
    start = today - timedelta(days=days)
    dates = [start + timedelta(days=i) for i in range(days)]
    rows, series = [], {}
    for s in stores:
        for m, (_, cat, base, *_rest) in zip(meds, MEDICINES):
            pop = rng.uniform(0.6, 1.5)
            amp, peak = SEASON[cat]
            lam = []
            for d in dates:
                season = 1 + amp * np.cos(2 * np.pi * (d.timetuple().tm_yday - peak) / 365.25)
                refill = 1.25 if (cat == "chronic" and d.day <= 5) else 1.0
                lam.append(base * pop * season * WEEKDAY[d.weekday()] * refill)
            q = rng.poisson(np.array(lam))
            series[(s.id, m.id)] = q
    injected = []
    keys = list(series)
    for k in rng.choice(len(keys), size=10, replace=False):          # sales spikes
        key = keys[k]
        day = int(rng.integers(days - 60, days - 2))
        before = int(series[key][day])
        series[key][day] = int(max(before * 5, before + 25))
        injected.append({"type": "spike", "store_id": key[0], "medicine_id": key[1], "date": dates[day].isoformat(), "quantity": int(series[key][day])})
    for k in rng.choice(len(keys), size=3, replace=False):           # zero-sales streak (e.g. supply problem)
        key = keys[k]
        day = int(rng.integers(days - 40, days - 6))
        series[key][day:day + 3] = 0
        injected.append({"type": "drop", "store_id": key[0], "medicine_id": key[1], "date": dates[day].isoformat(), "quantity": 0, "days": 3})
    for (s_id, m_id), q in series.items():
        for d, v in zip(dates, q):
            if v > 0:
                rows.append(DailySales(store_id=s_id, medicine_id=m_id, date=d, quantity=int(v)))
    db.add_all(rows)

    # ---------------- current stock in batches
    batch_count = 0
    for s in stores:
        for m, (_, cat, base, cost, mrp, _rx) in zip(meds, MEDICINES):
            avg = max(float(series[(s.id, m.id)][-28:].mean()), 0.3)
            r = rng.random()
            cover = rng.uniform(1, 4) if r < 0.15 else (rng.uniform(70, 130) if r < 0.30 else rng.uniform(10, 28))
            total = max(int(avg * cover), 2)
            n_batches = 1 if total < 15 else int(rng.integers(1, 4))
            shares = rng.dirichlet(np.ones(n_batches))
            for j in range(n_batches):
                qty = max(int(total * shares[j]), 1)
                if cover > 60 and j == 0:                         # over-stock: old big batch with short remaining life
                    life = int(rng.integers(25, 75))
                elif rng.random() < 0.05:
                    life = -int(rng.integers(2, 20))              # an expired batch someone forgot to remove
                else:
                    life = int(rng.integers(15, 500)) if j else int(rng.integers(20, 200))
                b = Batch(medicine_id=m.id, batch_no=f"B{m.id:02d}{s.id}{j}{int(rng.integers(100, 999))}",
                          expiry_date=today + timedelta(days=life), cost_price=float(cost), mrp=float(mrp))
                db.add(b)
                db.flush()
                db.add(Stock(store_id=s.id, batch_id=b.id, quantity=qty))
                batch_count += 1
    db.commit()
    info = {"stores": len(stores), "medicines": len(meds), "sales_rows": len(rows), "batches": batch_count,
            "history_from": dates[0].isoformat(), "history_to": dates[-1].isoformat(), "injected_anomalies": injected}
    if out_dir:
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "injected_anomalies.json").write_text(json.dumps(injected, indent=2))
    return info
