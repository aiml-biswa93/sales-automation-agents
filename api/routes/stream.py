"""
Stream Router — Server-Sent Events (SSE)

Clients subscribe here to receive live agent output as the graph executes.
Every node emits events: researcher finds leads, scorer ranks them,
outreach writes emails, engagement detects replies — all streamed in real time.

Phase 1: Demo generator simulates the full pipeline.
Phase 5: Real astream_events() from the compiled LangGraph graph.
"""

import asyncio
import json
import uuid
from fastapi import APIRouter
from sse_starlette.sse import EventSourceResponse

router = APIRouter()


async def _demo_event_generator(run_id: str):
    """
    Simulates the full LinkedIn → Gmail → DM Queue pipeline event stream.
    Replace with graph.astream_events() in Phase 5.
    """
    steps = [
        # Researcher
        {"agent": "researcher", "status": "running",
         "msg": "Searching LinkedIn for VP Sales / Head of Revenue in SaaS (10–500 employees)..."},
        {"agent": "researcher", "status": "running",
         "msg": "Found 8 profiles via Proxycurl. Enriching with work emails..."},
        {"agent": "researcher", "status": "running",
         "msg": "✓ Enriched: Sarah Chen @ Acme SaaS — work email verified"},
        {"agent": "researcher", "status": "running",
         "msg": "✓ Enriched: Mark Davis @ TechCorp — work email verified"},
        {"agent": "researcher", "status": "done",
         "msg": "Research complete — 8 leads enriched with LinkedIn data + verified emails."},

        # Scorer
        {"agent": "scorer", "status": "running",
         "msg": "Scoring 8 leads against ICP (SaaS, 10–500 emp, VP/Head titles)..."},
        {"agent": "scorer", "status": "running",
         "msg": "Sarah Chen: 91/100 ✅  |  Mark Davis: 87/100 ✅  |  Priya Nair: 82/100 ✅"},
        {"agent": "scorer", "status": "done",
         "msg": "Scoring complete — 5 leads above threshold (80+). 3 filtered out."},

        # Outreach
        {"agent": "outreach", "status": "running",
         "msg": "Writing personalised email for Sarah Chen @ Acme SaaS..."},
        {"agent": "outreach", "status": "running",
         "msg": "📧 Gmail draft created for sarah.chen@acmesaas.com"},
        {"agent": "outreach", "status": "running",
         "msg": "💬 LinkedIn DM queued for Sarah Chen — awaiting your approval"},
        {"agent": "outreach", "status": "running",
         "msg": "Writing personalised email for Mark Davis @ TechCorp..."},
        {"agent": "outreach", "status": "running",
         "msg": "📧 Gmail draft created for mark.davis@techcorp.com"},
        {"agent": "outreach", "status": "running",
         "msg": "💬 LinkedIn DM queued for Mark Davis — awaiting your approval"},
        {"agent": "outreach", "status": "done",
         "msg": "Outreach complete — 5 Gmail drafts created, 5 LinkedIn DMs in queue."},

        # Engagement
        {"agent": "engagement", "status": "running",
         "msg": "Scanning Gmail inbox for replies to previous outreach..."},
        {"agent": "engagement", "status": "running",
         "msg": "🔥 HOT LEAD: Reply detected from Emma Larsson @ NexGen — intent: INTERESTED"},
        {"agent": "engagement", "status": "running",
         "msg": "Follow-up draft created in Gmail thread — ready for your review"},
        {"agent": "engagement", "status": "done",
         "msg": "Engagement scan complete — 1 hot lead, 1 follow-up draft created."},

        # Done
        {"agent": "orchestrator", "status": "complete",
         "msg": "✅ Run complete — 5 qualified leads, 5 Gmail drafts, 5 LinkedIn DMs pending approval, 1 hot reply."},
    ]

    for step in steps:
        await asyncio.sleep(1.0)
        yield {
            "event": "agent_update",
            "data":  json.dumps({**step, "run_id": run_id}),
        }

    yield {
        "event": "done",
        "data":  json.dumps({"run_id": run_id, "message": "Stream closed"}),
    }


@router.get("/runs/{run_id}")
async def stream_run(run_id: str):
    """
    Subscribe to live agent updates for a research run.

    JavaScript example:
        const es = new EventSource(`/stream/runs/${runId}`);
        es.addEventListener('agent_update', e => {
            const data = JSON.parse(e.data);
            console.log(`[${data.agent}] ${data.msg}`);
        });
        es.addEventListener('done', () => es.close());
    """
    return EventSourceResponse(_demo_event_generator(run_id))


@router.get("/demo")
async def stream_demo():
    """Quick demo stream with a fresh run_id — for testing the SSE connection."""
    return EventSourceResponse(_demo_event_generator(str(uuid.uuid4())))
