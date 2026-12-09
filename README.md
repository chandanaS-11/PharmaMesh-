# PharmaMesh+ — Smart Inventory & Pharmacy Intelligence

Multi-store pharmacy inventory, FEFO billing, ML demand forecasting, anomaly detection, and inter-store stock transfers with per-store authentication, `HttpOnly` cookie sessions, self-service recovery, and strict store isolation.

---

## Key Features & Architecture

| Feature | Backend | Frontend |
|---|---|---|
| Store Auth, Registration, Claim & Recovery | `routers/auth.py`, `services/auth.py`, `services/mailer.py` (`HttpOnly` cookies + Bearer/OAuth2, Forgot Username/Password) | `pages/Login.jsx`, `pages/Register.jsx`, `pages/Settings.jsx`, first-login password gate |
| Batch/Expiry Inventory & Audit Disposal | `services/inventory.py` (`GET /inventory`, `POST /inventory/receive`, `/dispose`, `GET /disposals`) | `pages/Inventory.jsx` (filters, CSV export, expired disposal & audit log) |
| FEFO Billing & Prescription Enforcement | `services/inventory.py` (`POST /billing/sale`, `GET /billing/recent`, `[Rx]` verification) | `pages/Billing.jsx` (earliest-expiry-first deduction, Rx reference capture) |
| Expiry & Stock-Out Alerts | `services/alerts.py`, `GET /alerts` | `pages/Alerts.jsx` (severity/type filters, drill-down actions) |
| Demand Forecasting (Cached) | `services/forecasting.py` (`GET /forecast/{store}/{medicine}`, `/evaluation`, `/retrain`) | `pages/Forecast.jsx` (XGBoost vs baselines + `joblib` model cache) |
| Reorder Recommendations | `services/reorder.py`, `GET /reorder` | `pages/Reorder.jsx` (lead-time + safety-stock calculations, urgency filters, CSV) |
| Inter-Store Mesh Transfers | `services/mesh.py`, `routers/mesh.py` (`GET /mesh/recommendations`, `POST /mesh/transfers`, `/approve`, `/reject`) | `pages/Mesh.jsx` (Overview, Recommendations, Pending Requests, History, confirmations) |
| Sales Anomaly Detection | `services/anomaly.py`, `GET /anomalies` | `pages/Anomalies.jsx` (Isolation Forest spikes/drops + zero-sales streaks) |
| Store Dashboard | `services/dashboard.py` (`GET /dashboard/summary`, `/sales-trend`) | `pages/Dashboard.jsx` (store KPIs, 60-day trend, category stock chart) |

---

## Authentication, Onboarding & Security Model

- **Automatic First-Time Setup**: On startup, `init_store_accounts()` idempotently initializes accounts (`store1`..`store4`) for any store without an account, never overwriting existing accounts.
- **Temporary Credentials & First-Login Gate**: Without configured `.env` passwords, cryptographically random temporary passwords are stored as salted `scrypt` hashes in SQLite and written once (in development mode) to `backend/data/first_login_credentials.txt` (removed automatically after all stores change temporary passwords). Logging in with a temporary password forces setting a strong personal password (min 8 chars with uppercase, lowercase, number, and symbol) before accessing store routes.
- **Self-Service Registration & Store Claiming**:
  - New stores can register via **Register Store** (`POST /auth/register` → `/register/verify`).
  - Preinitialized unclaimed stores can verify ownership via **Register Store → Claim preinitialized store** (`POST /auth/claim/request` → `/claim/complete`) or via the local dev CLI (`manage_accounts.py onboard`).
- **Username & Password Recovery**:
  - **Forgot Username?** (`POST /auth/forgot-username`) and **Forgot password?** (`POST /auth/forgot-password`) operate on each store's unique verified email (`Settings`), return uniform anti-enumeration responses, rate-limit requests, and hash reset/verification tokens with SHA-256.
  - Password changes and resets immediately invalidate active store sessions.
- **Session & CSRF Protection**:
  - Browser sign-in (`POST /api/auth/login`) issues an `HttpOnly`, `SameSite=Lax` (`Secure` in production) session cookie (`pharmamesh_session`) via Vite's same-origin `/api` proxy—no tokens are stored in `localStorage` or `sessionStorage`.
  - Cookie-authenticated mutating requests require the `X-Requested-With: PharmaMesh` header.
  - All store data endpoints enforce per-store isolation on the backend (`ensure_store_access`).
  - Swagger UI (`http://127.0.0.1:8000/docs`) supports `StoreOAuth2` and `BearerAuth` for developer API testing.

---

## Configuration

### Backend (`backend/.env`)

Copy `backend/.env.example` to `backend/.env` and customize as needed:

```env
PHARMAMESH_ENV=development
PHARMAMESH_FRONTEND_URL=http://localhost:5173
PHARMAMESH_SESSION_TTL_HOURS=24
PHARMAMESH_RESET_TOKEN_TTL_MINUTES=30
PHARMAMESH_EMAIL_VERIFY_TOKEN_TTL_MINUTES=30

# Optional: freeze evaluation date to match the seeded demo dataset (2025-11-17 to 2026-11-16)
# PHARMAMESH_TODAY=2026-11-17

# Optional SMTP settings (required in production; falls back to dev_outbox.json in development)
# SMTP_HOST=smtp.example.com
# SMTP_PORT=587
# SMTP_USER=your-smtp-user
# SMTP_PASSWORD=your-smtp-password
# SMTP_FROM=noreply@pharmamesh.local
# SMTP_USE_TLS=true
```

> **Development Email Fallback**: When `PHARMAMESH_ENV=development`, verification, registration, claim, username recovery, and password reset emails are written to `backend/data/dev_outbox.json` if `SMTP_HOST` is blank or if SMTP delivery fails. In `PHARMAMESH_ENV=production`, `dev_outbox.json` is disabled and working SMTP configuration is required.

> **Demo Date Note**: Seeded `daily_sales` records span `2025-11-17` through `2026-11-16`. When testing **Forecast**, **Reorder**, or **Mesh Transfers** against the static demo snapshot without adding recent sales, set `PHARMAMESH_TODAY=2026-11-17` and restart Uvicorn completely (`uvicorn --reload` only watches `.py` files, not `.env`).

### Frontend (`frontend/.env`)

No `frontend/.env` file is required by default—Vite proxies `/api/*` requests to `http://127.0.0.1:8000` so `HttpOnly` cookies remain same-origin. Copy `frontend/.env.example` to `frontend/.env` only if overriding `VITE_API_URL`.

---

## Local CLI Utilities (Developer / Recovery)

Manage store accounts or generate local single-use onboarding tokens without SMTP (`onboard` is disabled in `PHARMAMESH_ENV=production`):

```powershell
cd c:\pharmaMesh\backend
.\venv\Scripts\activate
python -m scripts.manage_accounts list
python -m scripts.manage_accounts onboard --store-id 1 --email owner1@example.com
python -m scripts.manage_accounts reset-temp --store-id 1
python -m scripts.manage_accounts set --store-id 1 --username store1 --email store1@example.com
```

---

## Running Locally (Windows PowerShell)

### 1. Backend API

```powershell
cd c:\pharmaMesh\backend
.\venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```

- Swagger API Docs: http://127.0.0.1:8000/docs

### 2. Frontend App

```powershell
cd c:\pharmaMesh\frontend
npm install
npm run dev
```

- Web App: http://localhost:5173

---

## Running Tests & Production Build

### Backend (`pytest`)

```powershell
cd c:\pharmaMesh\backend
.\venv\Scripts\python.exe -m pytest -v
```

### Frontend (`vitest` & `vite build`)

```powershell
cd c:\pharmaMesh\frontend
npm test
npm run build
```

For live end-to-end tests (`src/__tests__/app.live.test.jsx`) against a running backend:

```powershell
cd c:\pharmaMesh\frontend
$env:LIVE_USERNAME="store1"
$env:LIVE_PASSWORD="<your-store1-password>"
npm run test:live
```
