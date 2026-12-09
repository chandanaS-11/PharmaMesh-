"""Anomaly detection on daily sales using Isolation Forest.

Scale-free features (z-score, ratio to recent average) let one model work across fast and slow medicines.
A simple rule gate removes tiny, uninteresting deviations so the list stays short and useful.
"""
from datetime import date

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Medicine, Store
from .history import load_history


def detect_anomalies(
    db: Session,
    today: date,
    days: int = 90,
    contamination: float = 0.01,
    limit: int = 50,
    store_id: int | None = None,
) -> dict:
    as_of = date.fromordinal(today.toordinal() - 1)
    df = load_history(db, as_of, days=days)
    if df.empty:
        return {"anomalies": [], "window_days": days}
    g = df.groupby(["store_id", "medicine_id"])["quantity"]
    df["mean"], df["std"] = g.transform("mean"), g.transform("std")
    df["z"] = (df["quantity"] - df["mean"]) / (df["std"] + 1e-6)
    df["ratio"] = df["quantity"] / (df["mean"] + 1e-6)
    feats = df[["z", "ratio"]].to_numpy()
    iso = IsolationForest(n_estimators=200, contamination=contamination, random_state=42).fit(feats)
    df["flag"] = iso.predict(feats) == -1
    df["score"] = -iso.score_samples(feats)
    # Gate: random Poisson-like noise has spread about sqrt(mean). Only keep points far outside that.
    excess = (df["quantity"] - df["mean"]).abs()
    hits = df[df["flag"] & (df["z"].abs() >= 3) & (excess >= 4 * np.sqrt(df["mean"] + 1)) & (excess >= 5)]
    if store_id is not None:
        hits = hits[hits["store_id"] == store_id]
    meds = {m.id: m.name for m in db.scalars(select(Medicine))}
    stores = {s.id: s.name for s in db.scalars(select(Store))}
    out = []
    for _, r in hits.sort_values("score", ascending=False).head(limit).iterrows():
        out.append({"store_id": int(r.store_id), "store_name": stores[int(r.store_id)],
                    "medicine_id": int(r.medicine_id), "medicine_name": meds[int(r.medicine_id)],
                    "date": r.date.date().isoformat(), "quantity": float(r.quantity),
                    "typical_daily": round(float(r["mean"]), 1), "z_score": round(float(r.z), 1),
                    "kind": "spike" if r.z > 0 else "drop", "anomaly_score": round(float(r.score), 3),
                    "message": f"Sold {int(r.quantity)} units vs a typical {r['mean']:.1f}/day."})
    # Second rule: a run of zero-sales days on a medicine that normally sells well (stock-out, billing gap or supply problem)
    for (s_id, m_id), grp in df.groupby(["store_id", "medicine_id"]):
        if store_id is not None and int(s_id) != store_id:
            continue
        mean = float(grp["quantity"].mean())
        if mean < 4:
            continue
        zero = (grp["quantity"].to_numpy() == 0)
        run_start = None
        for i, z in enumerate(list(zero) + [False]):
            if z and run_start is None:
                run_start = i
            elif not z and run_start is not None:
                length = i - run_start
                if length >= 2:
                    d0 = grp["date"].iloc[run_start]
                    out.append({"store_id": int(s_id), "store_name": stores[int(s_id)], "medicine_id": int(m_id),
                                "medicine_name": meds[int(m_id)], "date": d0.date().isoformat(), "quantity": 0.0,
                                "typical_daily": round(mean, 1), "z_score": None, "kind": "zero_streak",
                                "anomaly_score": round(min(1.0, length / 5), 3), "days": int(length),
                                "message": f"No sales for {length} days on a medicine that normally sells {mean:.1f}/day."})
                run_start = None
    out.sort(key=lambda a: -a["anomaly_score"])
    return {"anomalies": out[:limit], "window_days": days,
            "method": ("Isolation Forest on z-score and ratio-to-average, gated to remove ordinary random noise; "
                       "plus a rule for streaks of zero-sales days on fast-moving medicines.")}
