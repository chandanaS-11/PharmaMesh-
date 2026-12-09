# PharmaMesh+ - Smart Inventory and Pharmacy Intelligence

Multi-store pharmacy inventory, FEFO billing, demand forecasting, anomaly detection, and inter-store stock transfers with per-store authentication, password recovery, and isolation.

## Features

| Feature | Backend | Frontend |
|---|---|---|
| Store authentication, registration & recovery | `routers/auth.py`, `services/auth.py`, `services/mailer.py` | `pages/Login.jsx`, `pages/Register.jsx`, `pages/Settings.jsx`, first-login password gate |
| Batch + expiry inventory & disposal | `services/inventory.py`, `GET /inventory`, `POST /inventory/receive`, `POST /inventory/dispose`, `GET /inventory/disposals` | `pages/Inventory.jsx` (filters, CSV export, disposal audit log) |
| FEFO billing + Rx verification | `POST /billing/sale`, `GET /billing/recent` | `pages/Billing.jsx` (FEFO deduction, `[Rx]` verification reference) |
| Alerts | `services/alerts.py`, `GET /alerts` | `pages/Alerts.jsx` (severity/type filters, drill-down links) |
| Demand forecasting (cached) | `services/forecasting.py`, `GET /forecast/{store}/{medicine}`, `GET /forecast/evaluation` | `pages/Forecast.jsx` (XGBoost vs baselines + joblib disk cache) |
| Reorder suggestions | `services/reorder.py`, `GET /reorder` | `pages/Reorder.jsx` (urgency filters, CSV export) |
| Mesh transfers | `services/mesh.py`, `GET /mesh/recommendations`, `POST /mesh/transfers`, `/approve`, `/reject` | `pages/Mesh.jsx` (Overview, Recommendations, Pending, History, confirmations) |
| Anomaly detection | `services/anomaly.py`, `GET /anomalies` | `pages/Anomalies.jsx` (Isolation Forest spikes/drops + zero-sales streaks) |
| Dashboard | `services/dashboard.py`, `GET /dashboard/summary`, `/dashboard/sales-trend` | `pages/Dashboard.jsx` (store KPIs, sales trend, category stock chart) |

## Automatic Store Initialization & Security Setup

No manual CLI command or hardcoded frontend password is required to start using PharmaMesh+:

1. **First-time startup**: On backend startup, `init_store_accounts()` automatically creates accounts for all 4 pharmacy stores (`store1`..`store4`) if they do not exist yet, without overwriting existing accounts.
2. **Temporary credentials**: If no password is configured in `backend/.env` for a store, a cryptographically random temporary password is generated, stored only as a salted `scrypt` hash in SQLite, and written once (in development mode) to `backend/data/first_login_credentials.txt` (gitignored).
3. **Forced password change on first login**: Logging in with a temporary password requires setting a strong personal password (min 8 chars with uppercase, lowercase, number, and symbol) before accessing any store pages or API endpoints. Once all stores have changed their temporary passwords, `first_login_credentials.txt` is automatically deleted.
4. **Onboarding / Claiming preinitialized stores**: A store owner whose preinitialized account is not yet verified (`email_verified = False` or `must_change_password = True`) can also claim it from **Register Store → Claim preinitialized store** by verifying ownership of the store's registered email (`POST /auth/claim/request` → `POST /auth/claim/complete`), setting their own username and password. Once claimed and verified, duplicate registrations and further claims are blocked.
5. **Unique verified email per store for password recovery**: Each of the four stores maintains its own unique registered email address (`PHARMAMESH_STORE_1_EMAIL`..`PHARMAMESH_STORE_4_EMAIL`, or updated and verified individually in **Settings**). Only stores with a verified email can receive self-service password reset verification tokens.

### Optional Environment Configuration (`backend/.env`)

Copy `backend/.env.example` to `backend/.env` to customize environment behavior or configure SMTP for email delivery:

```env
PHARMAMESH_ENV=development
PHARMAMESH_FRONTEND_URL=http://localhost:5173
PHARMAMESH_SESSION_TTL_HOURS=24
PHARMAMESH_RESET_TOKEN_TTL_MINUTES=30
PHARMAMESH_EMAIL_VERIFY_TOKEN_TTL_MINUTES=30

# Optional SMTP settings (required in production for Forgot Password & Email Verification)
SMTP_HOST=smtp.example.com
SMTP_PORT=587
SMTP_USER=your-smtp-user
SMTP_PASSWORD=your-smtp-password
SMTP_FROM=noreply@pharmamesh.local
SMTP_USE_TLS=true
```

> **Development email fallback**: When `PHARMAMESH_ENV=development` and `SMTP_HOST` is blank, password reset and email verification messages are written locally to `backend/data/dev_outbox.json` (disabled in `PHARMAMESH_ENV=production`). Reset tokens are always stored hashed (SHA-256) and are never returned publicly in API responses.

### Developer / Administrator Account Recovery & Local Onboarding CLI

For local development when SMTP/Gmail is unavailable, you can provision a store's owner email and generate a single-use expiring claim token directly in your terminal (strictly disabled when `PHARMAMESH_ENV=production`):

```powershell
cd c:\pharmaMesh\backend
.\venv\Scripts\activate
python -m scripts.manage_accounts list
python -m scripts.manage_accounts onboard --store-id 1 --email owner1@example.com
python -m scripts.manage_accounts reset-temp --store-id 1
python -m scripts.manage_accounts set --store-id 1 --username store1 --email store1@example.com
```

### Frontend (`frontend/.env`)

By default, the Vite frontend proxies `/api/*` requests to `http://127.0.0.1:8000` so store sign-in uses same-origin `HttpOnly`, `SameSite=Lax` session cookies without storing tokens in `localStorage` or `sessionStorage` (`X-Requested-With: PharmaMesh` is sent on all requests for CSRF protection). Copy `frontend/.env.example` to `frontend/.env` only if you want to override `VITE_API_URL` directly (for example `http://127.0.0.1:8000`).

> **Swagger UI (`http://127.0.0.1:8000/docs`)**: Swagger remains available for developer API testing via its `Authorize` button (`StoreOAuth2` or `BearerAuth`), while pharmacy users log in through the web application (`http://localhost:5173`).

## Run Locally (Windows PowerShell)

### 1. Backend

```powershell
cd c:\pharmaMesh\backend
.\venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

API docs: http://127.0.0.1:8000/docs

### 2. Frontend

```powershell
cd c:\pharmaMesh\frontend
npm install
npm run dev
```

Dashboard: http://localhost:5173

## Running Tests

### Backend (`pytest`)

```powershell
cd c:\pharmaMesh\backend
.\venv\Scripts\python.exe -m pytest -v
```

### Frontend (`vitest` & production build)

```powershell
cd c:\pharmaMesh\frontend
npm test
npm run build
```

For end-to-end live tests against a running backend:

```powershell
cd c:\pharmaMesh\frontend
$env:LIVE_USERNAME="store1"
$env:LIVE_PASSWORD="<your-store1-password>"
npm run test:live
```
