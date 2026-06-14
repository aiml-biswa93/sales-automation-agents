"""
Sales Automation Agents — FastAPI Application Entry Point

Phase 1: Core API setup with health check, CORS, and router registration.
Later phases will add streaming endpoints and agent integration.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import structlog

from api.routes import leads, campaigns, stream

log = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup and shutdown logic."""
    log.info("🚀 Sales Automation API starting up")
    yield
    log.info("🛑 Sales Automation API shutting down")


app = FastAPI(
    title="Sales Automation Agents",
    description="Multi-agent AI system for B2B sales: lead research, scoring & outreach",
    version="0.1.0",
    lifespan=lifespan,
)

# CORS — adjust origins for production
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ──────────────────────────────────────────────────────────────────
app.include_router(leads.router,     prefix="/leads",     tags=["Leads"])
app.include_router(campaigns.router, prefix="/campaigns", tags=["Campaigns"])
app.include_router(stream.router,    prefix="/stream",    tags=["Stream"])


@app.get("/", tags=["Health"])
async def root():
    return {"status": "ok", "service": "sales-automation-agents"}


@app.get("/health", tags=["Health"])
async def health():
    return {"status": "healthy", "version": "0.1.0"}
