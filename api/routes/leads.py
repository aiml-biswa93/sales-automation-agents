"""
Leads Router — Phase 5: Real LangGraph integration

Endpoints:
  POST /leads/research   → start real graph run in background (202 + run_id)
  GET  /leads/runs/{id}  → check run status (reads from run_registry)
  GET  /leads/{lead_id}  → fetch a single lead
  GET  /leads            → list leads (with filters)

HOW IT WORKS (Phase 5):
  1. POST /leads/research
       → creates RunRecord in run_registry
       → starts _run_agent_graph() as a BackgroundTask
       → returns 202 immediately (< 5ms)

  2. _run_agent_graph() (background)
       → calls graph.astream_events() with SqliteSaver checkpointer
       → for each LangGraph event: translates → appends to RunRecord.events
       → populates _leads_db with outreach_leads when done
       → sets record.status = "complete"

  3. GET /stream/runs/{run_id}
       → reads RunRecord.events with a cursor
       → polls until record.status == "complete"
       → yields real events from the actual graph run

  4. GET /leads/runs/{run_id}
       → returns RunRecord.to_dict() (live status from background task)

CHECKPOINT_ENABLED env var:
  true  (default) — uses AsyncSqliteSaver, state persists to checkpoints.db
  false           — no checkpointer, used in tests to avoid disk I/O
"""

import asyncio
import json
import os
import uuid
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query

from api.models.schemas import (
    Lead, LeadResearchRequest, LeadResearchResponse, LeadStatus,
)
from api.core.run_registry import create_run, get_run, make_sse

router = APIRouter()

# ── In-memory lead store ──────────────────────────────────────────────────────
_leads_db: dict[str, Lead] = {}


# ── Pipeline nodes (for SSE event filtering) ─────────────────────────────────

_PIPELINE_NODES = {"researcher", "scorer", "outreach", "engagement"}


# ── Background task: real graph invocation ────────────────────────────────────

async def _run_agent_graph(run_id: str, request: LeadResearchRequest) -> None:
    """
    Real LangGraph pipeline invocation — runs after 202 is returned to client.

    Uses astream(stream_mode="updates") which yields {node_name: state_update}
    dicts after each node completes. This gives us:
      - Real-time SSE events per node (node_start, agent_update, node_end)
      - Accumulated final state we can count leads from
      - Proven to work (Phase 4 tests verify all 4 nodes yield updates)

    Flow:
      1. Mark run "running", append run_start SSE event
      2. For each node update: emit SSE events + accumulate state
      3. After stream: save outreach leads, mark run "complete"
      4. On error: mark "failed", append error SSE event
    """
    record = get_run(run_id)
    if not record:
        return

    record.status     = "running"
    record.started_at = datetime.now(timezone.utc).isoformat()
    record.append_event(make_sse("run_start", {"run_id": run_id, "status": "running"}))

    initial_state = {
        "run_id":           run_id,
        "campaign_id":      request.campaign_id,
        "icp":              request.icp,
        "max_leads":        request.max_leads,
        "raw_leads":        [],
        "scored_leads":     [],
        "outreach_leads":   [],
        "dm_queue":         [],
        "email_thread_ids": [],
        "engagement_events":[],
        "messages":         [],
        "error":            None,
        "completed":        False,
    }

    checkpoint_enabled = os.getenv("CHECKPOINT_ENABLED", "true").lower() == "true"

    try:
        from agents.graph import build_graph
        from agents.checkpoint import get_checkpointer, get_config

        if checkpoint_enabled:
            async with get_checkpointer() as cp:
                graph  = build_graph(checkpointer=cp)
                config = {"configurable": {"thread_id": run_id}}
        else:
            graph  = build_graph()
            config = None

        # Use astream(stream_mode="updates") — yields {node: state_update} dicts
        # We accumulate state via operator.add semantics (lists are extended, not replaced)
        acc = {k: (v[:] if isinstance(v, list) else v) for k, v in initial_state.items()}

        stream_kwargs = {"stream_mode": "updates"}
        if config:
            stream_kwargs["config"] = config

        async for chunk in graph.astream(initial_state, **stream_kwargs):
            for node_name, state_update in chunk.items():
                if not isinstance(state_update, dict):
                    continue

                # ── Accumulate state (operator.add reducer behaviour) ────────
                for key, val in state_update.items():
                    if isinstance(val, list) and isinstance(acc.get(key), list):
                        acc[key] = acc[key] + val
                    else:
                        acc[key] = val

                # ── Emit SSE events for pipeline nodes ───────────────────────
                if node_name in _PIPELINE_NODES:
                    record.append_event(make_sse("node_start", {
                        "node": node_name, "run_id": run_id,
                    }))
                    for msg in state_update.get("messages", []):
                        record.append_event(make_sse("agent_update", {
                            "agent": node_name, "msg": msg, "run_id": run_id,
                        }))
                    record.append_event(make_sse("node_end", {
                        "node": node_name, "run_id": run_id,
                    }))

        # ── Finalise ──────────────────────────────────────────────────────────
        for lead in acc.get("outreach_leads", []):
            _leads_db[lead.id] = lead

        record.leads_found      = len(acc.get("raw_leads",        []))
        record.qualified_count  = len(acc.get("scored_leads",     []))
        record.dm_count         = len(acc.get("dm_queue",         []))
        record.status           = "complete"
        record.completed_at     = datetime.now(timezone.utc).isoformat()
        record.append_event(make_sse("run_complete", {
            "run_id":          run_id,
            "leads_found":     record.leads_found,
            "qualified_count": record.qualified_count,
            "dm_count":        record.dm_count,
        }))

    except Exception as exc:
        record.status       = "failed"
        record.error        = str(exc)
        record.completed_at = datetime.now(timezone.utc).isoformat()
        record.append_event(make_sse("error", {"run_id": run_id, "error": str(exc)}))


# ── Routes ────────────────────────────────────────────────────────────────────

@router.post("/research", response_model=LeadResearchResponse, status_code=202)
async def start_lead_research(
    request: LeadResearchRequest,
    background_tasks: BackgroundTasks,
):
    """
    Start a real LangGraph research run asynchronously.

    Returns 202 immediately. The graph runs in the background.
    Subscribe to GET /stream/runs/{run_id} for live SSE events, or
    poll GET /leads/runs/{run_id} for status.

    WHY 202 NOT 200?
    200 = "here is your result"
    202 = "accepted, working on it, check /stream for live updates"
    The graph takes 30–90s in production (LLM + API calls). Never block HTTP.
    """
    run_id = str(uuid.uuid4())

    create_run(
        run_id=run_id,
        icp=request.icp.model_dump(),
        max_leads=request.max_leads,
        campaign_id=request.campaign_id,
    )

    background_tasks.add_task(_run_agent_graph, run_id, request)

    return LeadResearchResponse(
        run_id=run_id,
        status="queued",
        message=f"Run {run_id} queued. Stream live at /stream/runs/{run_id}",
    )


@router.get("/runs/{run_id}")
async def get_run_status(run_id: str):
    """Check the live status of a research run (reads from run_registry)."""
    record = get_run(run_id)
    if not record:
        raise HTTPException(status_code=404, detail=f"Run {run_id} not found")
    return record.to_dict()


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
