"""
Leads Router — Phase 1

Endpoints:
  POST /leads/research   → kick off multi-agent lead research run
  GET  /leads/{lead_id}  → fetch a single lead
  GET  /leads            → list leads (with filters)

Phase 3+ will wire these to the real LangGraph agent graph.
"""

import uuid
from fastapi import APIRouter, HTTPException, Query
from typing import List, Optional

from api.models.schemas import (
    Lead, LeadResearchRequest, LeadResearchResponse, LeadStatus
)

router = APIRouter()

# ── In-memory store (replaced by DB in Phase 5) ──────────────────────────────
_leads_db: dict[str, Lead] = {}
_runs: dict[str, dict] = {}


@router.post("/research", response_model=LeadResearchResponse, status_code=202)
async def start_lead_research(request: LeadResearchRequest):
    """
    Kick off an async lead research run.

    The multi-agent graph (Researcher → Scorer → Outreach) runs in the
    background. Poll /leads or subscribe to /stream/runs/{run_id} for progress.

    Phase 1: Returns a stub run_id.
    Phase 3: Wired to LangGraph agent graph.
    """
    run_id = str(uuid.uuid4())
    _runs[run_id] = {
        "id": run_id,
        "status": "queued",
        "icp": request.icp.model_dump(),
        "max_leads": request.max_leads,
        "campaign_id": request.campaign_id,
    }
    # TODO (Phase 3): await agent_graph.ainvoke({"run_id": run_id, ...})
    return LeadResearchResponse(
        run_id=run_id,
        status="queued",
        message="Lead research run queued. Subscribe to /stream/runs/{run_id} for live updates.",
    )


@router.get("", response_model=List[Lead])
async def list_leads(
    status: Optional[LeadStatus] = Query(None),
    min_score: Optional[float] = Query(None, ge=0, le=100),
    limit: int = Query(50, ge=1, le=500),
):
    """List leads with optional filters on status and score."""
    leads = list(_leads_db.values())
    if status:
        leads = [l for l in leads if l.status == status]
    if min_score is not None:
        leads = [l for l in leads if l.score is not None and l.score >= min_score]
    return leads[:limit]


@router.get("/{lead_id}", response_model=Lead)
async def get_lead(lead_id: str):
    """Fetch a single lead by ID."""
    lead = _leads_db.get(lead_id)
    if not lead:
        raise HTTPException(status_code=404, detail=f"Lead {lead_id} not found")
    return lead
