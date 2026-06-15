"""
Stream Router — Real SSE from LangGraph (Phase 5)

Two SSE modes:

  GET /stream/runs/{run_id}   [PRIMARY]
    Subscribes to an existing run started by POST /leads/research.
    Reads from RunRecord.events with a cursor — events are never lost
    even if the client connects after the run started.
    Polls until record.status in ("complete", "failed").

  GET /stream/demo            [UTILITY]
    Starts a fresh graph run inline (no prior POST needed).
    Uses astream() node-by-node for fast, lightweight demo.

JavaScript client example:
    const es = new EventSource(`/stream/runs/${runId}`);
    es.addEventListener('node_start',   e => console.log('▶', JSON.parse(e.data).node));
    es.addEventListener('agent_update', e => console.log(JSON.parse(e.data).msg));
    es.addEventListener('token',        e => process.stdout.write(JSON.parse(e.data).content));
    es.addEventListener('run_complete', e => { console.log('✅', JSON.parse(e.data)); es.close(); });
    es.addEventListener('error',        e => { console.error(JSON.parse(e.data)); es.close(); });
"""

import asyncio
import json
import uuid
from fastapi import APIRouter
from sse_starlette.sse import EventSourceResponse

from api.core.run_registry import get_run, make_sse

router = APIRouter()


# ── Primary: subscribe to an existing run ────────────────────────────────────

async def _run_event_generator(run_id: str):
    """
    Subscribe to RunRecord.events for a run started by POST /leads/research.

    Design:
      - Maintains a cursor into record.events (append-only list)
      - Emits any new events since last cursor position
      - Polls every 50ms (asyncio.sleep(0.05)) for new events
      - Stops when record.status is "complete" or "failed" AND cursor caught up

    This replay-from-cursor approach means:
      - Late SSE connections still see all events (no events lost)
      - Multiple clients can subscribe to the same run simultaneously
      - Works even if the run finishes before the first SSE connect
    """
    record = get_run(run_id)

    if not record:
        # Run not found — emit an error and close
        yield make_sse("error", {"run_id": run_id, "error": "Run not found. Start a run first with POST /leads/research"})
        yield make_sse("done",  {"run_id": run_id})
        return

    cursor = 0

    while True:
        # ── Drain all new events ──────────────────────────────────────────────
        while cursor < len(record.events):
            yield record.events[cursor]
            cursor += 1

        # ── Check if run is finished ──────────────────────────────────────────
        if record.status in ("complete", "failed") and cursor >= len(record.events):
            break

        # ── Poll: wait for more events ────────────────────────────────────────
        await asyncio.sleep(0.05)

    yield make_sse("done", {"run_id": run_id, "status": record.status})


# ── Demo: inline graph run (no prior POST needed) ─────────────────────────────

async def _demo_event_generator(run_id: str):
    """
    Start a real graph run inline and stream node-by-node events.
    Uses astream(stream_mode='updates') which yields {node: state_update} dicts.
    No checkpointing — fast, lightweight, for demo/testing.
    """
    from agents.graph import build_graph
    from api.models.schemas import ICPProfile

    initial_state = {
        "run_id":           run_id,
        "campaign_id":      "demo",
        "icp": ICPProfile(
            industry="SaaS",
            company_size_min=10,
            company_size_max=500,
            job_titles=["VP Sales", "CRO"],
        ),
        "max_leads":        3,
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

    graph = build_graph()

    async for chunk in graph.astream(initial_state, stream_mode="updates"):
        for node_name, state_update in chunk.items():
            messages = state_update.get("messages", []) if isinstance(state_update, dict) else []
            for msg in messages:
                yield make_sse("agent_update", {
                    "agent":  node_name,
                    "msg":    msg,
                    "run_id": run_id,
                })
            yield make_sse("node_end", {"node": node_name, "run_id": run_id})

    yield make_sse("done", {"run_id": run_id, "message": "Stream closed"})


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("/runs/{run_id}")
async def stream_run(run_id: str):
    """
    Subscribe to live SSE events for a research run.

    The run must have been started via POST /leads/research.
    Events are replayed from the beginning — late connections miss nothing.

    Event types:
      run_start     — run transitioned to "running"
      node_start    — a pipeline node began (researcher / scorer / outreach / engagement)
      agent_update  — a human-readable log line from inside the node
      token         — an LLM token (when OPENAI_API_KEY is set)
      node_end      — a node finished
      run_complete  — pipeline done, includes lead/dm counts
      error         — run failed with error message
      done          — stream closed
    """
    return EventSourceResponse(_run_event_generator(run_id))


@router.get("/demo")
async def stream_demo():
    """
    Quick demo SSE stream — starts a fresh graph run without needing POST.
    Good for testing the SSE connection and event format.
    """
    return EventSourceResponse(_demo_event_generator(str(uuid.uuid4())))
