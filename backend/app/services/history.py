"""Load sales history from the database as zero-filled pandas data."""
from datetime import date, timedelta

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import DailySales


def load_history(db: Session, as_of: date, days: int | None = None) -> pd.DataFrame:
    """Daily sales up to and including `as_of`. Missing days are filled with zero sales.

    Columns: store_id, medicine_id, date (datetime64), quantity (float). One row per series per day.
    """
    q = select(DailySales.store_id, DailySales.medicine_id, DailySales.date, DailySales.quantity).where(DailySales.date <= as_of)
    if days:
        q = q.where(DailySales.date > as_of - timedelta(days=days))
    rows = db.execute(q).all()
    cols = ["store_id", "medicine_id", "date", "quantity"]
    if not rows:
        return pd.DataFrame(columns=cols)
    df = pd.DataFrame(rows, columns=cols)
    df["date"] = pd.to_datetime(df["date"])
    start = pd.Timestamp(as_of - timedelta(days=days - 1)) if days else df["date"].min()
    idx = pd.date_range(start, pd.Timestamp(as_of))
    pairs = df[["store_id", "medicine_id"]].drop_duplicates()
    grid = pairs.merge(pd.DataFrame({"date": idx}), how="cross")
    out = grid.merge(df, on=["store_id", "medicine_id", "date"], how="left")
    out["quantity"] = out["quantity"].fillna(0.0).astype(float)
    return out.sort_values(["store_id", "medicine_id", "date"]).reset_index(drop=True)


def to_matrix(df: pd.DataFrame):
    """Turn the long table into (pairs, dates, Y) where Y[i, t] is the sales of series i on day t."""
    pairs = df[["store_id", "medicine_id"]].drop_duplicates().sort_values(["store_id", "medicine_id"]).to_numpy()
    dates = np.sort(df["date"].unique())
    n, T = len(pairs), len(dates)
    Y = df.sort_values(["store_id", "medicine_id", "date"])["quantity"].to_numpy().reshape(n, T)
    return pairs, pd.to_datetime(dates), Y


def recent_demand_stats(db: Session, as_of: date, days: int = 28) -> dict[tuple[int, int], tuple[float, float]]:
    """(mean, std) of daily sales over the last `days` days for every store/medicine pair."""
    df = load_history(db, as_of, days=days)
    if df.empty:
        return {}
    g = df.groupby(["store_id", "medicine_id"])["quantity"]
    mean, std = g.mean(), g.std(ddof=0)
    return {k: (float(mean[k]), float(std[k])) for k in mean.index}
