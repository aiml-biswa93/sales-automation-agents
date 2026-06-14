"""
Stream Router — Server-Sent Events (SSE)

Clients subscribe here to receive live token-by-token agent output.
This is the "live dashboard" your clients see while agents run.

Phase 1: Demo SSE stream.
Phase 5: Wired to real LangGraph streaming output.
"""

import asyncio
import json
from fastapi import APIRouter
from sse_starlette.sse import EventSourceResponse

router = APIRouter()


async def _demo_event_generator(run_id: str):
    """
    Simulates the event stream a LangGraph agent graph will produce.
    Each dict becomes a Server-Sent Event the client receives in real time.

    Phase 5 replaces this with:
        async for event in agent_graph.astream_events({"run_id": run_id}, ...):
            yield event
    """
    steps = [
        {"agent": "researcher",  "status": "running",  "msg": "Searching LinkedIn for leads matching ICP..."},
        {"agent": "researcher",  "status": "running",  "msg": "Found 12 potential leads. Fetching details..."},
        {"agent": "researcher",  "status": "done",     "msg": "Research complete. 12 leads collected."},
        {"agent": "scorer",      "status": "running",  "msg": "Scoring leads against ICP criteria..."},
        {"agent": "scorer",      "status": "done",     "msg": "Scoring complete. Top 5 leads above 75/100."},
        {"agent": "outreach",    "status": "running",  "msg": "Writing personalised email for Sarah Chen @ Acme..."},
        {"agent": "outreach",    "status": "running",  "msg": "Writing personalised email for Mark Davis @ TechCorp..."},
        {"agent": "outreach",    "status": "done",     "msg": "5 outreach emails ready. Pushing to CRM..."},
        {"agent": "orchestrator","status": "complete", "msg": "Run complete. 5 qualified leads added to campaign."},
    ]

    for step in steps:
        await asyncio.sleep(1.2)   # simulate agent think time
        yield {
            "event": "agent_update",
            "data": json.dumps({**step, "run_id": run_id}),
        }

    yield {
        "event": "done",
        "data": json.dumps({"run_id": run_id, "message": "Stream closed"}),
    }


@router.get("/runs/{run_id}")
async def stream_run(run_id: str):
    """
    Subscribe to live agent updates for a research run.

    Connect with:
        const es = new EventSource('/stream/runs/{run_id}');
        es.addEventListener('agent_update', e => console.log(JSON.parse(e.data)));
    """
    return EventSourceResponse(_demo_event_generator(run_id))
