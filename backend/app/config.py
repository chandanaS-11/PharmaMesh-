"""Central settings. Change these numbers to tune the business rules."""
import os
from datetime import date

LEAD_TIME_DAYS = 3            # days between ordering and receiving stock
REVIEW_DAYS = 7               # how many days of demand one order should cover (after lead time)
SAFETY_Z = 1.65               # z-score for ~95% service level (safety stock)
NEAR_EXPIRY_DAYS = 60         # batches expiring within this many days raise an alert
MIN_TRANSFER_SHELF_DAYS = 21  # do not move a batch with less shelf life than this
TRANSIT_DAYS = 1              # assumed days to move stock between stores
COVER_TARGET_DAYS = 14        # a store is "short" if it has less than this many days of cover
FORECAST_HORIZON = 14         # days forecast ahead


def today() -> date:
    """Return today's date. Set PHARMAMESH_TODAY=YYYY-MM-DD to freeze time (used by tests)."""
    s = os.getenv("PHARMAMESH_TODAY")
    return date.fromisoformat(s) if s else date.today()
