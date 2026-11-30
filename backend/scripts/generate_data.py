"""Create (or recreate) the demo database.   Usage:  python -m scripts.generate_data [--days 365] [--seed 42]"""
import argparse
from pathlib import Path

from app import config
from app.database import Base, SessionLocal, engine
from app.seed import generate


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=365, help="days of sales history to generate")
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        info = generate(db, config.today(), days=args.days, seed=args.seed, out_dir=Path("data"))
    print("Demo data created:")
    for k, v in info.items():
        if k != "injected_anomalies":
            print(f"  {k}: {v}")
    print(f"  injected_anomalies: {len(info['injected_anomalies'])} (saved to data/injected_anomalies.json)")


if __name__ == "__main__":
    main()
