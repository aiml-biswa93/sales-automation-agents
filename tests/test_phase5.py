"""
Phase 5 Tests — Full FastAPI + LangGraph Integration

Tests the complete request-to-stream lifecycle:
  POST /leads/research  → 202 + run_id
  Background task       → real graph.ainvoke() populates run_registry
  GET /leads/runs/{id}  → live status from run_registry
  GET /leads            → outreach_leads saved after run completes
  GET /stream/runs/{id} → SSE events from run_registry.events
  GET /stream/demo      → inline graph run via astream()

Run: pytest tests/test_phase5.py -v
"""

import asyncio
import json
import pytest
from httpx import ASGITransport, AsyncClient

from api.main import app


# ── App client ────────────────────────────────────────────────────────────────

@pytest.fixture
def client():
    from starlette.testclient import TestClient
    return TestClient(app)


# ── Helpers ───────────────────────────────────────────────────────────────────

RESEARCH_PAYLOAD = {
    "icp": {
        "industry": "SaaS",
        "company_size_min": 10,
        "company_size_max": 500,
        "job_titles": ["VP Sales", "CRO"],
    },
    "max_leads": 3,
}


# ══════════════════════════════════════════════════════════════════════════════
# Run Registry Unit Tests
# ══════════════════════════════════════════════════════════════════════════════

def test_run_registry_create_and_get():
    from api.core.run_registry import create_run, get_run
    record = create_run("test-run-001", icp={"industry": "SaaS"}, max_leads=5)
    assert record.run_id     == "test-run-001"
    assert record.status     == "queued"
    assert record.max_leads  == 5
    assert len(record.events) == 0

    fetched = get_run("test-run-001")
    assert fetched is record  # same object


def test_run_registry_get_missing_returns_none():
    from api.core.run_registry import get_run
    assert get_run("no-such-run") is None


def test_run_registry_append_event():
    from api.core.run_registry import create_run, make_sse
    record = create_run("evt-test", icp={}, max_leads=3)
    ev = make_sse("node_start", {"node": "researcher"})
    record.append_event(ev)
    assert len(record.events) == 1
    assert record.events[0]["event"] == "node_start"


def test_run_registry_to_dict():
    from api.core.run_registry import create_run
    record = create_run("dict-test", icp={"industry": "SaaS"}, max_leads=5, campaign_id="camp-1")
    d = record.to_dict()
    assert d["id"]          == "dict-test"
    assert d["status"]      == "queued"
    assert d["campaign_id"] == "camp-1"
    assert "events" not in d   # events list is not in the public dict


def test_run_registry_clear():
    from api.core.run_registry import create_run, get_run, clear_all
    create_run("r1", icp={}, max_leads=3)
    create_run("r2", icp={}, max_leads=3)
    clear_all()
    assert get_run("r1") is None
    assert get_run("r2") is None


def test_make_sse_produces_valid_json():
    from api.core.run_registry import make_sse
    ev = make_sse("agent_update", {"msg": "hello", "run_id": "r1"})
    assert ev["event"] == "agent_update"
    data = json.loads(ev["data"])
    assert data["msg"]    == "hello"
    assert data["run_id"] == "r1"


# ══════════════════════════════════════════════════════════════════════════════
# POST /leads/research → real graph run
# ══════════════════════════════════════════════════════════════════════════════

def test_research_returns_202_with_run_id(client):
    resp = client.post("/leads/research", json=RESEARCH_PAYLOAD)
    assert resp.status_code == 202
    body = resp.json()
    assert "run_id"   in body
    assert body["status"] == "queued"
    assert "/stream/runs/" in body["message"]


def test_research_creates_run_registry_entry(client):
    from api.core.run_registry import get_run
    resp = client.post("/leads/research", json=RESEARCH_PAYLOAD)
    run_id = resp.json()["run_id"]
    # TestClient runs background tasks synchronously
    record = get_run(run_id)
    assert record is not None


def test_research_background_task_completes(client):
    """
    TestClient runs BackgroundTasks synchronously in the same thread,
    so by the time post() returns, the graph has already finished.
    """
    resp = client.post("/leads/research", json=RESEARCH_PAYLOAD)
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]

    from api.core.run_registry import get_run
    record = get_run(run_id)
    assert record.status == "complete"
    assert record.leads_found > 0
    assert record.qualified_count > 0


def test_research_populates_leads_db(client):
    """After run completes, GET /leads should return outreach-ready leads."""
    client.post("/leads/research", json=RESEARCH_PAYLOAD)
    leads_resp = client.get("/leads")
    assert leads_resp.status_code == 200
    leads = leads_resp.json()
    assert len(leads) >= 1
    for lead in leads:
        assert "first_name"   in lead
        assert "company"      in lead
        assert "outreach_copy" in lead


def test_research_run_has_events_logged(client):
    """Background task should append SSE events to RunRecord.events."""
    resp = client.post("/leads/research", json=RESEARCH_PAYLOAD)
    run_id = resp.json()["run_id"]

    from api.core.run_registry import get_run
    record = get_run(run_id)
    assert len(record.events) > 0

    # Should have at least a run_start and run_complete event
    event_types = {e["event"] for e in record.events}
    assert "run_start"    in event_types
    assert "run_complete" in event_types


def test_research_events_contain_node_updates(client):
    """Events log must include agent_update events from each pipeline node."""
    resp = client.post("/leads/research", json=RESEARCH_PAYLOAD)
    run_id = resp.json()["run_id"]

    from api.core.run_registry import get_run
    record = get_run(run_id)

    agents_seen = set()
    for ev in record.events:
        if ev["event"] == "agent_update":
            data = json.loads(ev["data"])
            agents_seen.add(data.get("agent", ""))

    assert "researcher" in agents_seen
    assert "scorer"     in agents_seen
    assert "outreach"   in agents_seen
    assert "engagement" in agents_seen


# ══════════════════════════════════════════════════════════════════════════════
# GET /leads/runs/{run_id} — status endpoint reads from run_registry
# ══════════════════════════════════════════════════════════════════════════════

def test_run_status_queued_then_complete(client):
    resp = client.post("/leads/research", json=RESEARCH_PAYLOAD)
    run_id = resp.json()["run_id"]

    status_resp = client.get(f"/leads/runs/{run_id}")
    assert status_resp.status_code == 200
    status = status_resp.json()
    assert status["id"]     == run_id
    # TestClient runs BG tasks sync — will be complete already
    assert status["status"] in ("queued", "running", "complete")


def test_run_status_404_for_unknown_run(client):
    resp = client.get("/leads/runs/no-such-run")
    assert resp.status_code == 404


def test_run_status_complete_has_counts(client):
    resp = client.post("/leads/research", json=RESEARCH_PAYLOAD)
    run_id = resp.json()["run_id"]

    status = client.get(f"/leads/runs/{run_id}").json()
    assert status["leads_found"]     >= 0
    assert status["qualified_count"] >= 0
    assert status["dm_count"]        >= 0


# ══════════════════════════════════════════════════════════════════════════════
# GET /leads — filters work after real run
# ══════════════════════════════════════════════════════════════════════════════

def test_leads_list_after_run(client):
    client.post("/leads/research", json=RESEARCH_PAYLOAD)
    resp = client.get("/leads")
    assert resp.status_code == 200
    assert isinstance(resp.json(), list)


def test_leads_outreach_copy_set(client):
    """Every lead from a completed run should have outreach_copy populated."""
    client.post("/leads/research", json=RESEARCH_PAYLOAD)
    leads = client.get("/leads").json()
    for lead in leads:
        assert lead.get("outreach_copy"), f"Lead {lead['first_name']} missing outreach_copy"


def test_leads_score_in_range(client):
    client.post("/leads/research", json=RESEARCH_PAYLOAD)
    leads = client.get("/leads").json()
    for lead in leads:
        score = lead.get("score")
        if score is not None:
            assert 0 <= score <= 100


# ══════════════════════════════════════════════════════════════════════════════
# SSE Stream: /stream/runs/{run_id} — subscribes to RunRecord.events
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_stream_run_emits_events_from_registry():
    """
    After a completed run, the SSE stream should replay all recorded events.
    Uses the cursor-based _run_event_generator which replays from record.events.
    """
    from api.routes.stream import _run_event_generator
    from api.core.run_registry import create_run, make_sse

    # Simulate a completed run with pre-populated events
    record = create_run("stream-test-001", icp={"industry": "SaaS"}, max_leads=3)
    record.events = [
        make_sse("run_start",    {"run_id": "stream-test-001", "status": "running"}),
        make_sse("node_start",   {"node": "researcher", "run_id": "stream-test-001"}),
        make_sse("agent_update", {"agent": "researcher", "msg": "Searching...", "run_id": "stream-test-001"}),
        make_sse("node_end",     {"node": "researcher", "run_id": "stream-test-001"}),
        make_sse("run_complete", {"run_id": "stream-test-001", "leads_found": 3}),
    ]
    record.status = "complete"

    events = []
    async for ev in _run_event_generator("stream-test-001"):
        events.append(ev)

    event_types = {e["event"] for e in events}
    assert "run_start"    in event_types
    assert "node_start"   in event_types
    assert "agent_update" in event_types
    assert "run_complete" in event_types
    assert "done"         in event_types  # sentinel emitted by generator


@pytest.mark.asyncio
async def test_stream_run_unknown_id_returns_error():
    """Unknown run_id should emit error + done, not crash."""
    from api.routes.stream import _run_event_generator

    events = []
    async for ev in _run_event_generator("no-such-run-id"):
        events.append(ev)

    event_types = {e["event"] for e in events}
    assert "error" in event_types
    assert "done"  in event_types


@pytest.mark.asyncio
async def test_stream_run_replays_for_late_subscriber():
    """
    Events emitted before the SSE client connects should be replayed.
    Cursor starts at 0 — all events in record.events are emitted.
    """
    from api.routes.stream import _run_event_generator
    from api.core.run_registry import create_run, make_sse

    record = create_run("late-sub-001", icp={}, max_leads=3)
    # Pre-populate 10 events (simulates events logged before client connects)
    for i in range(10):
        record.append_event(make_sse("agent_update", {
            "agent": "researcher", "msg": f"Event {i}", "run_id": "late-sub-001"
        }))
    record.status = "complete"

    received = []
    async for ev in _run_event_generator("late-sub-001"):
        received.append(ev)

    # All 10 pre-existing events + 1 done sentinel
    agent_updates = [e for e in received if e["event"] == "agent_update"]
    assert len(agent_updates) == 10


# ══════════════════════════════════════════════════════════════════════════════
# SSE Stream: /stream/demo — inline graph run
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_demo_stream_emits_all_nodes():
    from api.routes.stream import _demo_event_generator

    agents_seen = set()
    async for ev in _demo_event_generator("demo-test-001"):
        if ev["event"] == "agent_update":
            data = json.loads(ev["data"])
            agents_seen.add(data.get("agent", ""))

    assert "researcher" in agents_seen
    assert "scorer"     in agents_seen
    assert "outreach"   in agents_seen
    assert "engagement" in agents_seen


@pytest.mark.asyncio
async def test_demo_stream_closes_with_done():
    from api.routes.stream import _demo_event_generator

    last_event = None
    async for ev in _demo_event_generator("demo-done-test"):
        last_event = ev

    assert last_event is not None
    assert last_event["event"] == "done"


# ══════════════════════════════════════════════════════════════════════════════
# MCP Tool Call Integration (researcher MCP mode)
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_researcher_mcp_mode_calls_linkedin_server():
    """
    When USE_MCP_RESEARCHER=true, researcher_node calls linkedin_server via
    MCP ClientSession (stdio transport).

    This test spawns the actual MCP server subprocess and verifies
    the full: researcher_node → MCP Client → linkedin_server → Lead objects
    call chain works end-to-end in dev mode (no PROXYCURL_API_KEY needed).
    """
    import os
    from agents.researcher import researcher_node
    from api.models.schemas import ICPProfile

    # Set MCP mode — linkedin_server will use dev stubs (no Proxycurl key)
    original_mcp = os.environ.get("USE_MCP_RESEARCHER")
    os.environ["USE_MCP_RESEARCHER"] = "true"

    try:
        state = {
            "run_id":     "mcp-test-001",
            "icp":        ICPProfile(industry="SaaS", job_titles=["VP Sales"], company_size_min=10, company_size_max=500),
            "max_leads":  3,
            "raw_leads":  [], "scored_leads": [], "outreach_leads": [],
            "dm_queue":   [], "email_thread_ids": [], "engagement_events": [],
            "messages":   [], "error": None, "completed": False,
        }
        result = await researcher_node(state)

        assert len(result["raw_leads"]) >= 1
        msgs = " ".join(result["messages"])
        # MCP mode should say it's calling the MCP server
        assert "MCP" in msgs or "linkedin_server" in msgs

        for lead in result["raw_leads"]:
            assert lead.first_name
            assert lead.company
    finally:
        if original_mcp is None:
            os.environ.pop("USE_MCP_RESEARCHER", None)
        else:
            os.environ["USE_MCP_RESEARCHER"] = original_mcp


@pytest.mark.asyncio
async def test_researcher_mcp_fallback_on_error(monkeypatch):
    """
    If the MCP server call fails, researcher_node should fall back to stubs
    gracefully rather than crashing the pipeline.
    """
    import os
    from agents.researcher import researcher_node
    from api.models.schemas import ICPProfile

    monkeypatch.setenv("USE_MCP_RESEARCHER", "true")
    monkeypatch.setenv("PROXYCURL_API_KEY", "fake-key-triggers-mcp-path")

    # Patch _mcp_research_leads to simulate a server failure
    import agents.researcher as researcher_module
    original = researcher_module._mcp_research_leads

    async def _failing_mcp(*args, **kwargs):
        raise ConnectionError("MCP server failed to start")

    monkeypatch.setattr(researcher_module, "_mcp_research_leads", _failing_mcp)

    state = {
        "run_id":     "mcp-fallback-test",
        "icp":        ICPProfile(industry="SaaS", job_titles=["VP Sales"], company_size_min=10, company_size_max=500),
        "max_leads":  3,
        "raw_leads":  [], "scored_leads": [], "outreach_leads": [],
        "dm_queue":   [], "email_thread_ids": [], "engagement_events": [],
        "messages":   [], "error": None, "completed": False,
    }

    result = await researcher_node(state)

    # Should have fallen back to stubs — pipeline continues
    assert len(result["raw_leads"]) >= 1
    msgs = " ".join(result["messages"])
    assert "fallback" in msgs.lower() or "stub" in msgs.lower()
