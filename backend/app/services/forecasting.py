"""Demand forecasting.

Models compared:
  * moving_average_14  - baseline: flat forecast = average of the last 14 days
  * seasonal_naive_7   - baseline: same weekday last week
  * xgboost            - one global gradient-boosting model trained on all store/medicine series

The XGBoost model learns from lag features (yesterday, last week, 2 weeks ago, rolling means) plus calendar
features (weekday, month, day-of-year) and which store/medicine it is. Multi-day forecasts are made recursively:
each predicted day becomes input for the next.
"""
from datetime import date, timedelta

import joblib
import numpy as np
import pandas as pd
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from xgboost import XGBRegressor

from ..config import FORECAST_HORIZON, model_cache_dir
from ..models import DailySales
from .history import load_history, to_matrix

FEATURES = ["lag1", "lag7", "lag14", "roll7", "roll28", "dow", "month", "doy_sin", "doy_cos", "medicine_id", "store_id"]
MIN_HISTORY_DAYS = 60

_MODEL: dict = {}      # {"model":..., "trained_until": date, "row_count": int}
_FC_CACHE: dict = {}   # forecast cache, valid for one (as_of, horizon, row_count)


def reset_cache(clear_disk: bool = False):
    _MODEL.clear()
    _FC_CACHE.clear()
    if clear_disk:
        path = model_cache_dir() / "xgb_demand.joblib"
        if path.exists():
            path.unlink()


def _history_signature(db: Session, as_of: date) -> int:
    """Count DailySales rows up to as_of (and sum of quantities) to detect data updates."""
    count, total_qty = db.execute(
        select(func.count(DailySales.id), func.coalesce(func.sum(DailySales.quantity), 0))
        .where(DailySales.date <= as_of)
    ).one()
    return int(count or 0) * 1_000_000_007 + int(total_qty or 0)


# ------------------------------------------------------------------ features
def _calendar(dates: pd.DatetimeIndex) -> pd.DataFrame:
    doy = dates.dayofyear.to_numpy()
    return pd.DataFrame({"dow": dates.dayofweek.to_numpy(), "month": dates.month.to_numpy(),
                         "doy_sin": np.sin(2 * np.pi * doy / 365.25), "doy_cos": np.cos(2 * np.pi * doy / 365.25)})


def _training_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Build lag/rolling features for every row of the long table (using only past days)."""
    df = df.sort_values(["store_id", "medicine_id", "date"]).copy()
    g = df.groupby(["store_id", "medicine_id"])["quantity"]
    df["lag1"], df["lag7"], df["lag14"] = g.shift(1), g.shift(7), g.shift(14)
    df["roll7"] = g.transform(lambda s: s.shift(1).rolling(7).mean())
    df["roll28"] = g.transform(lambda s: s.shift(1).rolling(28).mean())
    cal = _calendar(pd.DatetimeIndex(df["date"]))
    for c in cal.columns:
        df[c] = cal[c].to_numpy()
    return df.dropna(subset=["lag1", "lag7", "lag14", "roll7", "roll28"])


def train_model(df: pd.DataFrame, cutoff: pd.Timestamp | None = None) -> XGBRegressor:
    if cutoff is not None:
        df = df[df["date"] <= cutoff]
    tf = _training_frame(df)
    model = XGBRegressor(n_estimators=300, max_depth=5, learning_rate=0.05, subsample=0.8, colsample_bytree=0.9,
                         objective="count:poisson", random_state=42, n_jobs=1)
    model.fit(tf[FEATURES], tf["quantity"])
    return model


def _step_features(Y: np.ndarray, store_ids, med_ids, target: pd.Timestamp) -> np.ndarray:
    n = Y.shape[0]
    doy = target.dayofyear
    cols = [Y[:, -1], Y[:, -7], Y[:, -14], Y[:, -7:].mean(axis=1), Y[:, -28:].mean(axis=1),
            np.full(n, target.dayofweek), np.full(n, target.month),
            np.full(n, np.sin(2 * np.pi * doy / 365.25)), np.full(n, np.cos(2 * np.pi * doy / 365.25)),
            med_ids, store_ids]
    return np.column_stack(cols)


def forecast_matrix(model, Y: np.ndarray, store_ids, med_ids, start: pd.Timestamp, horizon: int) -> np.ndarray:
    """Recursive multi-day forecast for many series at once. Y has shape (series, days of history)."""
    n, T = Y.shape
    ext = np.hstack([Y, np.zeros((n, horizon))])
    for k in range(horizon):
        X = _step_features(ext[:, :T + k], store_ids, med_ids, start + pd.Timedelta(days=k))
        ext[:, T + k] = np.clip(model.predict(pd.DataFrame(X, columns=FEATURES)), 0, None)
    return ext[:, T:]


# ------------------------------------------------------------------ baselines
def moving_average_forecast(Y: np.ndarray, horizon: int, window: int = 14) -> np.ndarray:
    return np.repeat(Y[:, -window:].mean(axis=1, keepdims=True), horizon, axis=1)


def seasonal_naive_forecast(Y: np.ndarray, horizon: int) -> np.ndarray:
    week = Y[:, -7:]
    return np.tile(week, (1, int(np.ceil(horizon / 7))))[:, :horizon]


# ------------------------------------------------------------------ production model + cached forecasts
def _cache_file():
    return model_cache_dir() / "xgb_demand.joblib"


def _db_key(db: Session) -> str:
    bind = db.get_bind()
    return str(bind.url) if bind is not None else ""


def get_model(db: Session, as_of: date, force: bool = False) -> XGBRegressor | None:
    sig = _history_signature(db, as_of)
    db_key = _db_key(db)
    if (
        _MODEL
        and not force
        and _MODEL.get("trained_until") == as_of
        and _MODEL.get("data_sig") == sig
        and _MODEL.get("db_key") == db_key
    ):
        return _MODEL["model"]

    cache_path = _cache_file()
    if not force and cache_path.exists():
        try:
            saved = joblib.load(cache_path)
            if (
                isinstance(saved, dict)
                and saved.get("trained_until") == as_of
                and saved.get("data_sig") == sig
                and saved.get("db_key") == db_key
                and saved.get("model") is not None
            ):
                _MODEL.clear()
                _MODEL.update(saved)
                _FC_CACHE.clear()
                return _MODEL["model"]
        except Exception:
            pass

    df = load_history(db, as_of)
    if df.empty or df["date"].nunique() < MIN_HISTORY_DAYS:
        return None
    model = train_model(df)
    payload = {"model": model, "trained_until": as_of, "data_sig": sig, "db_key": db_key}
    _MODEL.clear()
    _MODEL.update(payload)
    _FC_CACHE.clear()
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(payload, cache_path)
    except Exception:
        pass
    return model


def forecast_all(db: Session, today: date, horizon: int = FORECAST_HORIZON) -> dict | None:
    """Forecast every store/medicine pair for the next `horizon` days starting today.

    Uses history up to yesterday. Returns {"index": {(store, med): row}, "dates": [...], "yhat": array, "pairs": array}.
    """
    as_of = today - timedelta(days=1)
    sig = _history_signature(db, as_of)
    db_key = _db_key(db)
    key = (as_of, horizon, sig, db_key)
    if key in _FC_CACHE:
        return _FC_CACHE[key]
    model = get_model(db, as_of)
    if model is None:
        return None
    df = load_history(db, as_of)
    pairs, dates, Y = to_matrix(df)
    start = pd.Timestamp(today)
    yhat = forecast_matrix(model, Y, pairs[:, 0], pairs[:, 1], start, horizon)
    result = {"pairs": pairs, "Y": Y, "dates": [start + pd.Timedelta(days=k) for k in range(horizon)], "yhat": yhat,
              "index": {(int(p[0]), int(p[1])): i for i, p in enumerate(pairs)}, "history_dates": dates}
    _FC_CACHE[key] = result
    return result


def forecast_series(db: Session, today: date, store_id: int, medicine_id: int, horizon: int = FORECAST_HORIZON) -> dict | None:
    fc = forecast_all(db, today, horizon)
    if fc is None or (store_id, medicine_id) not in fc["index"]:
        return None
    i = fc["index"][(store_id, medicine_id)]
    y = fc["yhat"][i]
    recent = fc["Y"][i, -28:]
    sigma = float(recent.std())
    hist_dates, hist_vals = fc["history_dates"][-30:], fc["Y"][i, -30:]
    return {
        "store_id": store_id, "medicine_id": medicine_id, "model": "xgboost",
        "forecast": [{"date": d.date().isoformat(), "yhat": round(float(v), 2),
                      "lower": round(max(0.0, float(v) - 1.28 * sigma), 2), "upper": round(float(v) + 1.28 * sigma, 2)}
                     for d, v in zip(fc["dates"], y)],
        "history": [{"date": d.date().isoformat(), "quantity": float(v)} for d, v in zip(hist_dates, hist_vals)],
        "total_next_7_days": round(float(y[:7].sum()), 1), "avg_daily": round(float(y.mean()), 2),
        "note": "Range = forecast +/- 1.28 x recent daily variability (roughly an 80% band).",
    }


# ------------------------------------------------------------------ evaluation (for Review/viva)
def evaluate(db: Session, today: date, test_days: int = 28, step: int = 7) -> dict | None:
    """Rolling-origin evaluation on the last `test_days` days. No data leakage: the model is trained only on
    data before the first test origin, then asked to forecast `step` days ahead from each origin."""
    as_of = today - timedelta(days=1)
    sig = _history_signature(db, as_of)
    db_key = _db_key(db)
    key = ("eval", as_of, test_days, step, sig, db_key)
    if key in _FC_CACHE:
        return _FC_CACHE[key]
    df = load_history(db, as_of)
    if df.empty or df["date"].nunique() < MIN_HISTORY_DAYS + test_days:
        return None
    pairs, dates, Y = to_matrix(df)
    T = Y.shape[1]
    first = T - test_days
    model = train_model(df, cutoff=dates[first - 1])
    preds = {"xgboost": [], "moving_average_14": [], "seasonal_naive_7": []}
    actual = []
    for o in range(first, T - step + 1, step):
        hist = Y[:, :o]
        preds["xgboost"].append(forecast_matrix(model, hist, pairs[:, 0], pairs[:, 1], dates[o], step))
        preds["moving_average_14"].append(moving_average_forecast(hist, step))
        preds["seasonal_naive_7"].append(seasonal_naive_forecast(hist, step))
        actual.append(Y[:, o:o + step])
    A = np.hstack(actual)
    P = {k: np.hstack(v) for k, v in preds.items()}
    total_actual = float(A.sum())

    def metrics(p):
        err = p - A
        wape = round(float(np.abs(err).sum() / total_actual * 100), 2) if total_actual > 0 else 0.0
        return {"wape": wape,
                "mae": round(float(np.abs(err).mean()), 3), "rmse": round(float(np.sqrt((err ** 2).mean())), 3)}

    table = [{"model": k, **metrics(v)} for k, v in P.items()]
    base = next(r for r in table if r["model"] == "moving_average_14")["wape"]
    for r in table:
        r["improvement_vs_moving_average_pct"] = round((base - r["wape"]) / base * 100, 1) if base > 0 else 0.0
    result = {"test_period": [dates[first].date().isoformat(), dates[-1].date().isoformat()],
              "forecast_horizon_days": step, "series_evaluated": int(len(pairs)),
              "metrics": sorted(table, key=lambda r: r["wape"]),
              "note": "WAPE = sum of absolute errors / sum of actual sales (lower is better)."}
    _FC_CACHE[key] = result
    return result
