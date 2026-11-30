"""Expiry risk: how much of each batch is expected to expire unsold?"""
from datetime import date


def expected_unsold(batches: list[dict], daily_demand: float, today: date) -> dict[int, float]:
    """Simulate first-expiry-first-out (FEFO) selling at a constant daily demand.

    batches: dicts with batch_id, qty, expiry (date). Returns {batch_id: units expected to be left at expiry}.
    Example: 100 units, expiry in 10 days, demand 2/day -> 11 selling days x 2 = 22 sold, 78 unsold.
    """
    bs = sorted(batches, key=lambda b: b["expiry"])
    remaining = [float(b["qty"]) for b in bs]
    result: dict[int, float] = {}
    t_prev = 0
    for i, b in enumerate(bs):
        t_i = max((b["expiry"] - today).days + 1, 0)      # selling days up to and including expiry day
        capacity = daily_demand * max(t_i - t_prev, 0)     # demand during this window
        j = i
        while capacity > 1e-9 and j < len(bs):             # demand takes earliest-expiring stock first
            take = min(remaining[j], capacity)
            remaining[j] -= take
            capacity -= take
            j += 1
        result[b["batch_id"]] = remaining[i]
        remaining[i] = 0.0                                  # whatever is left expires and is discarded
        t_prev = t_i
    return result
