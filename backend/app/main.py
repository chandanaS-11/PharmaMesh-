from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from .database import SessionLocal, ensure_schema
from .routers import auth, intelligence, inventory, mesh
from .services.auth import init_accounts_from_env
from .services.inventory import BusinessError

ensure_schema()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    ensure_schema()
    with SessionLocal() as db:
        init_accounts_from_env(db)
    yield


API_DESCRIPTION = """
Smart inventory and pharmacy intelligence: batch/expiry inventory, FEFO billing, alerts,
demand forecasting, anomaly detection, and inter-store stock transfers.

### Authentication Architecture

* **Web Application (Primary)**: Store users sign in on the React login page, which issues an `HttpOnly`, `SameSite=Lax` (`Secure` in production) session cookie (`pharmamesh_session`) with CSRF header enforcement (`X-Requested-With: PharmaMesh`).
* **Swagger UI (`/docs`, Developer Testing)**: Swagger authorization remains available for developer testing and is not required for normal web app usage. Click **Authorize** and use either:
  1. **StoreOAuth2**: Enter store `username` and `password` directly; Swagger calls `POST /auth/login` and attaches the Bearer token.
  2. **BearerAuth**: Call `POST /auth/login` with JSON, copy `access_token`, and paste it under **BearerAuth**.

> **First-login accounts**: If `/auth/login` returns `"must_change_password": true`, call `POST /auth/change-password` first before accessing operational store routes. All inventory, billing, alert, forecast, reorder, anomaly, and transfer endpoints enforce strict per-store isolation.
""".strip()

app = FastAPI(
    title="PharmaMesh+ API",
    version="0.1.0",
    lifespan=lifespan,
    description=API_DESCRIPTION,
    swagger_ui_parameters={"persistAuthorization": True},
)


def custom_openapi():
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
    )
    # Convert FastAPI's combined AND security [{BearerAuth: [], StoreOAuth2: []}] into OR
    # so authorizing either BearerAuth OR StoreOAuth2 unlocks endpoints in Swagger UI.
    for path_item in schema.get("paths", {}).values():
        for op in path_item.values():
            if not isinstance(op, dict):
                continue
            sec = op.get("security")
            if sec and len(sec) == 1 and set(sec[0].keys()) == {"BearerAuth", "StoreOAuth2"}:
                op["security"] = [{"BearerAuth": []}, {"StoreOAuth2": []}]
    app.openapi_schema = schema
    return app.openapi_schema


app.openapi = custom_openapi
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(BusinessError)
def business_error_handler(_: Request, exc: BusinessError):
    return JSONResponse(status_code=exc.status, content={"error": exc.message, **exc.detail})


@app.get("/", tags=["system"])
def health():
    return {"app": "PharmaMesh+", "status": "ok", "docs": "/docs"}


app.include_router(auth.router)
app.include_router(inventory.router)
app.include_router(intelligence.router)
app.include_router(mesh.router)
