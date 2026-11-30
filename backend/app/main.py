from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .database import Base, engine
from .routers import inventory, intelligence, mesh
from .services.inventory import BusinessError

Base.metadata.create_all(bind=engine)

app = FastAPI(title="PharmaMesh+ API", version="0.1.0",
              description="Smart inventory and pharmacy intelligence: batch/expiry inventory, FEFO billing, alerts, "
                          "demand forecasting, anomaly detection and inter-store stock transfers.")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                   allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(BusinessError)
def business_error_handler(_: Request, exc: BusinessError):
    return JSONResponse(status_code=exc.status, content={"error": exc.message, **exc.detail})


@app.get("/", tags=["system"])
def health():
    return {"app": "PharmaMesh+", "status": "ok", "docs": "/docs"}


app.include_router(inventory.router)
app.include_router(intelligence.router)
app.include_router(mesh.router)
