# PharmaMesh+ - Smart Inventory and Pharmacy Intelligence

Backend (Phase 1) of the Review project. React dashboard comes in Phase 2.

## What works now

| Feature | Where | How it works |
|---|---|---|
| Batch + expiry inventory | `services/inventory.py`, `GET /inventory`, `POST /inventory/receive` | Every medicine has batches; every batch has an expiry date and a quantity per store |
| FEFO billing | `POST /billing/sale` | Sells from the earliest-expiry batch first, never sells expired stock, all-or-nothing per bill |
| Alerts | `GET /alerts` | Rules: expired, near-expiry (60 days), low stock, stock-out, expected-to-expire-unsold |
| Demand forecasting | `GET /forecast/{store}/{medicine}`, `GET /forecast/evaluation` | One global XGBoost model vs two baselines, rolling-origin evaluation |
| Reorder suggestions | `GET /reorder` | Forecast over lead time + cover days + safety stock - stock on hand |
| Mesh transfers | `GET /mesh/recommendations`, `POST /mesh/transfers`, `/approve`, `/reject` | Moves stock that would expire unsold to stores that will run short |
| Anomaly detection | `GET /anomalies` | Isolation Forest + rule gate; plus zero-sales streak rule |
| Dashboard numbers | `GET /dashboard/summary` | Stock value, near-expiry value, alert counts, sales, per-store totals |

Not built yet (planned): login/roles (JWT), React dashboard, Docker. Held for Review 3 as agreed: drug chatbot, LSTM.

## Run it on Windows (PowerShell)

```
cd pharmamesh\backend
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
python -m scripts.generate_data
uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000/docs - an interactive page where you can try every endpoint.
Run the tests with `pytest`. To reset the demo data run `python -m scripts.generate_data` again.

## Folder map

```
backend/
  app/
    config.py          business-rule numbers (lead time, safety stock, near-expiry days ...)
    models.py          database tables
    main.py            FastAPI app
    seed.py            synthetic data generator
    routers/           the API endpoints (inventory, intelligence, mesh)
    services/          the logic: inventory, risk, forecasting, alerts, reorder, mesh, anomaly, dashboard
  scripts/generate_data.py
  tests/               23 automated tests
```

## Key ideas to be able to explain

**FEFO** (first-expiry-first-out): billing always takes stock from the batch that expires soonest.

**Expiry risk** (`services/risk.py`): simulate selling at the forecast daily demand, earliest expiry first; whatever is
left of a batch on its expiry day is "expected unsold". Example: 100 units, expiry in 10 days, demand 2/day -> 11 days
x 2 = 22 sold, 78 expected to expire.

**Mesh recommendation** (`services/mesh.py`): (1) find batches with expected-unsold units and at least 21 days of life
left; (2) find stores with fewer than 14 days of cover; (3) match biggest value at risk first, neediest then nearest
store first; (4) never send more than the receiver can sell before expiry. Every recommendation carries a plain-English
reason, and a manager must approve it.

**Forecasting** (`services/forecasting.py`): features are yesterday, same day last week, two weeks ago, 7- and 28-day
averages, weekday, month, season, store and medicine. Multi-day forecasts feed each predicted day back in.
Evaluation trains only on data before the test window (no leakage) and forecasts 7 days ahead from four origins.

**Reorder point**: forecast demand over lead time + safety stock (1.65 x demand variability x sqrt(lead time)).

## Results measured on the synthetic data (seed 42)

- Forecast error (WAPE, last 28 days, 96 store-medicine series): XGBoost 24.5%, moving average 25.6%,
  seasonal naive 33.1%. XGBoost beats the best baseline only modestly. Reason: daily sales in the generated
  data are Poisson-random, and even a model that knew the true average demand would score roughly 23% on this data.
  So the model is close to the best possible here. On real pharmacy data the gap may be larger or smaller.
- Anomaly detection found 12 of 13 injected problems (10 spikes, 3 zero-sales streaks) with 2 extra flags. The one
  missed was on a slow-selling medicine (under 4 units/day), which the zero-streak rule deliberately ignores.
- Mesh: 11 transfers recommended on the demo data, about 17,000 in stock value that would otherwise have expired.
  This is a simulation result on generated data, not a real-world saving.

Your numbers will be similar but not identical, because the generator is anchored to today's date.

## Honest limitations (say these in the review)

- All data is synthetic. No real pharmacy data was used.
- Transfer rules differ by state and licence; the system only recommends and a human approves.
- Demand is forecast per store and medicine from sales history only (no promotions, prices or outbreaks).
- No authentication yet. Transport cost and logistics are out of scope.
