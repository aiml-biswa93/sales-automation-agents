"""
Sales Automation Agents — FastAPI Application Entry Point
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
import structlog
from dotenv import load_dotenv

# Load .env before anything else — no-op if file is absent (e.g., when env
# vars are injected directly by Docker / CI / the OS).
load_dotenv()

from api.routes import leads, campaigns, stream
from api.routes import linkedin_queue

log = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("🚀 Sales Automation API starting up")
    yield
    log.info("🛑 Sales Automation API shutting down")


app = FastAPI(
    title="Sales Automation Agents",
    description=(
        "Multi-agent AI system for B2B sales: LinkedIn research (Proxycurl), "
        "lead scoring, personalised email + LinkedIn DM outreach, "
        "and Gmail engagement monitoring."
    ),
    version="0.2.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ── Routers ───────────────────────────────────────────────────────────────────
app.include_router(leads.router,          prefix="/leads",          tags=["Leads"])
app.include_router(campaigns.router,      prefix="/campaigns",      tags=["Campaigns"])
app.include_router(stream.router,         prefix="/stream",         tags=["Stream"])
app.include_router(linkedin_queue.router, prefix="/linkedin-queue", tags=["LinkedIn DM Queue"])


@app.get("/", tags=["Health"])
async def root():
    return {"status": "ok", "service": "sales-automation-agents", "version": "0.2.0"}


@app.get("/health", tags=["Health"])
async def health():
    from agents.llm import llm_backend_info
    return {"status": "healthy", "version": "0.2.0", **llm_backend_info()}
