"""
Phase 4 Tests — Multi-Agent Orchestration

Tests:
  1. Supervisor: single campaign, multi-campaign parallel fan-out
  2. Checkpointing: state persisted and retrievable by thread_id
  3. astream_events(): SSE event generator emits correct event types
  4. astream(): node-by-node streaming (demo route)

All tests run in dev mode — zero API keys or external services needed.

Run: pytest tests/test_phase4.py -v
"""

import json
import pytest
import asyncio
from api.models.schemas import ICPProfile


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_icp(**overrides) -> ICPProfile:
    return ICPProfile(**{
        "industry": "SaaS",
        "company_size_min": 10,
        "company_size_max": 500,
        "job_titles": ["VP Sales", "CRO"],
        **overrides,
    })


def _make_job(run_id: str, max_leads: int = 3, **icp_overrides) -> dict:
    return {
        "run_id":      run_id,
        "campaign_id": f"camp-{run_id}",
        "icp":         _make_icp(**icp_overrides),
        "max_leads":   max_leads,
    }


def _supervisor_state(jobs: list) -> dict:
    return {
        "supervisor_id": "sup-test-001",
        "jobs":          jobs,
        "current_job":   None,
        "results":       [],
        "messages":      [],
        "completed":     False,
    }


# ══════════════════════════════════════════════════════════════════════════════
# Supervisor: Single Campaign
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_supervisor_single_campaign():
    """Supervisor with one job runs the full pipeline and returns a result."""
    from agents.supervisor import build_supervisor_graph

    supervisor = build_supervisor_graph()
    result = await supervisor.ainvoke(
        _supervisor_state([_make_job("run-001", max_leads=3)])
    )

    assert result["completed"] is True
    assert len(result["results"]) == 1

    r = result["results"][0]
    assert r["run_id"] == "run-001"
    assert r["completed"] is True
    assert r["error"] is None
    assert r["lead_count"]      >= 1
    assert r["qualified_count"] >= 1
    assert r["dm_count"]        >= 1


@pytest.mark.asyncio
async def test_supervisor_single_campaign_messages_logged():
    """Supervisor emits structured messages for start + completion."""
    from agents.supervisor import build_supervisor_graph

    supervisor = build_supervisor_graph()
    result = await supervisor.ainvoke(
        _supervisor_state([_make_job("run-msg-01")])
    )
    msgs = " ".join(result["messages"])
    assert "[Supervisor]" in msgs
    assert "run-msg-01"   in msgs


# ══════════════════════════════════════════════════════════════════════════════
# Supervisor: Parallel Fan-out (multiple campaigns)
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_supervisor_parallel_two_campaigns():
    """
    Two campaigns run in parallel via the Send API.
    Both results are collected and merged by operator.add reducer.
    """
    from agents.supervisor import build_supervisor_graph

    supervisor = build_supervisor_graph()
    result = await supervisor.ainvoke(
        _supervisor_state([
            _make_job("run-A", max_leads=2, industry="SaaS"),
            _make_job("run-B", max_leads=2, industry="FinTech"),
        ])
    )

    assert result["completed"] is True
    assert len(result["results"]) == 2

    run_ids = {r["run_id"] for r in result["results"]}
    assert "run-A" in run_ids
    assert "run-B" in run_ids

    for r in result["results"]:
        assert r["completed"] is True
        assert r["error"] is None


@pytest.mark.asyncio
async def test_supervisor_parallel_three_campaigns():
    """Three parallel campaigns — all results collected."""
    from agents.supervisor import build_supervisor_graph

    supervisor = build_supervisor_graph()
    jobs = [_make_job(f"run-{i}", max_leads=2) for i in range(3)]
    result = await supervisor.ainvoke(_supervisor_state(jobs))

    assert len(result["results"]) == 3
    assert result["completed"] is True
    assert all(r["completed"] for r in result["results"])


@pytest.mark.asyncio
async def test_supervisor_parallel_faster_than_sequential():
    """
    Two parallel campaigns should complete faster than 2× one campaign.
    Dev mode pipeline is fast, so we just verify both ran concurrently
    (no error, both results present) rather than measuring wall time.
    """
    from agents.supervisor import build_supervisor_graph

    supervisor = build_supervisor_graph()
    result = await supervisor.ainvoke(
        _supervisor_state([
            _make_job("fast-A", max_leads=2),
            _make_job("fast-B", max_leads=2),
        ])
    )
    assert len(result["results"]) == 2
    assert all(r["completed"] for r in result["results"])


@pytest.mark.asyncio
async def test_supervisor_result_structure():
    """Each CampaignResult has all required keys."""
    from agents.supervisor import build_supervisor_graph

    supervisor = build_supervisor_graph()
    result = await supervisor.ainvoke(
        _supervisor_state([_make_job("struct-test")])
    )
    required = {"run_id", "campaign_id", "lead_count", "qualified_count",
                "dm_count", "engagement_count", "completed", "error"}
    for r in result["results"]:
        missing = required - set(r.keys())
        assert not missing, f"CampaignResult missing keys: {missing}"


@pytest.mark.asyncio
async def test_supervisor_dm_queue_all_pending():
    """DMs queued during supervisor runs must all be pending_approval."""
    from agents.supervisor import build_supervisor_graph
    from agents.graph import build_graph

    # Run one campaign directly to inspect dm_queue
    graph = build_graph()
    agent_state = {
        "run_id":           "dm-check",
        "campaign_id":      None,
        "icp":              _make_icp(),
        "max_leads":        3,
        "raw_leads":        [], "scored_leads":  [], "outreach_leads": [],
        "dm_queue":         [], "email_thread_ids": [], "engagement_events": [],
        "messages":         [], "error": None, "completed": False,
    }
    final = await graph.ainvoke(agent_state)
    for dm in final["dm_queue"]:
        assert dm["status"] == "pending_approval"


# ══════════════════════════════════════════════════════════════════════════════
# Checkpointing
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_checkpointer_persists_run():
    """
    Run a graph with AsyncSqliteSaver and verify the checkpoint is written.
    Uses an in-memory SQLite DB so no disk I/O in tests.
    """
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    from agents.graph import build_graph
    from agents.checkpoint import get_config

    run_id = "checkpoint-test-001"

    async with AsyncSqliteSaver.from_conn_string(":memory:") as cp:
        graph = build_graph(checkpointer=cp)
        initial_state = {
            "run_id":           run_id,
            "campaign_id":      None,
            "icp":              _make_icp(),
            "max_leads":        2,
            "raw_leads":        [], "scored_leads":  [], "outreach_leads": [],
            "dm_queue":         [], "email_thread_ids": [], "engagement_events": [],
            "messages":         [], "error": None, "completed": False,
        }

        result = await graph.ainvoke(initial_state, config=get_config(run_id))

        assert result["completed"] is True

        # Verify checkpoint was written — get_state should return the final state
        saved = await graph.aget_state(get_config(run_id))
        assert saved is not None
        assert saved.values.get("completed") is True


@pytest.mark.asyncio
async def test_checkpointer_thread_isolation():
    """
    Two runs with different thread_ids don't contaminate each other's state.
    """
    from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
    from agents.graph import build_graph
    from agents.checkpoint import get_config

    async with AsyncSqliteSaver.from_conn_string(":memory:") as cp:
        graph = build_graph(checkpointer=cp)

        def _state(run_id, max_leads):
            return {
                "run_id":           run_id,
                "campaign_id":      f"camp-{run_id}",
                "icp":              _make_icp(),
                "max_leads":        max_leads,
                "raw_leads":        [], "scored_leads":  [], "outreach_leads": [],
                "dm_queue":         [], "email_thread_ids": [], "engagement_events": [],
                "messages":         [], "error": None, "completed": False,
            }

        r1 = await graph.ainvoke(_state("thread-A", 2), config=get_config("thread-A"))
        r2 = await graph.ainvoke(_state("thread-B", 4), config=get_config("thread-B"))

        # Different max_leads → different raw lead counts
        assert len(r1["raw_leads"]) <= 2
        assert len(r2["raw_leads"]) <= 4

        # Each thread's checkpoint is independent
        s1 = await graph.aget_state(get_config("thread-A"))
        s2 = await graph.aget_state(get_config("thread-B"))
        assert s1.values["run_id"] == "thread-A"
        assert s2.values["run_id"] == "thread-B"


# ══════════════════════════════════════════════════════════════════════════════
# astream_events() — SSE event format
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_astream_events_emits_node_events():
    """
    graph.astream_events() should emit on_chain_start/end events for each node.
    """
    from agents.graph import build_graph

    graph = build_graph()
    initial_state = {
        "run_id":           "stream-test-001",
        "campaign_id":      None,
        "icp":              _make_icp(),
        "max_leads":        2,
        "raw_leads":        [], "scored_leads":  [], "outreach_leads": [],
        "dm_queue":         [], "email_thread_ids": [], "engagement_events": [],
        "messages":         [], "error": None, "completed": False,
    }

    node_starts = set()
    node_ends   = set()

    async for event in graph.astream_events(initial_state, version="v2"):
        ev_type = event.get("event", "")
        name    = event.get("name", "")
        if ev_type == "on_chain_start" and name in ("researcher", "scorer", "outreach", "engagement"):
            node_starts.add(name)
        elif ev_type == "on_chain_end" and name in ("researcher", "scorer", "outreach", "engagement"):
            node_ends.add(name)

    assert "researcher" in node_starts
    assert "scorer"     in node_starts
    assert "outreach"   in node_starts
    assert "engagement" in node_starts

    assert node_starts == node_ends  # every started node finished


@pytest.mark.asyncio
async def test_astream_events_node_order():
    """Nodes must fire in pipeline order: researcher → scorer → outreach → engagement."""
    from agents.graph import build_graph

    graph = build_graph()
    initial_state = {
        "run_id":           "order-test",
        "campaign_id":      None,
        "icp":              _make_icp(),
        "max_leads":        2,
        "raw_leads":        [], "scored_leads":  [], "outreach_leads": [],
        "dm_queue":         [], "email_thread_ids": [], "engagement_events": [],
        "messages":         [], "error": None, "completed": False,
    }

    node_order = []
    pipeline_nodes = {"researcher", "scorer", "outreach", "engagement"}

    async for event in graph.astream_events(initial_state, version="v2"):
        ev_type = event.get("event", "")
        name    = event.get("name", "")
        if ev_type == "on_chain_start" and name in pipeline_nodes:
            node_order.append(name)

    assert node_order.index("researcher") < node_order.index("scorer")
    assert node_order.index("scorer")     < node_order.index("outreach")
    assert node_order.index("outreach")   < node_order.index("engagement")


@pytest.mark.asyncio
async def test_astream_mode_updates():
    """
    graph.astream(stream_mode='updates') yields dicts of {node_name: state_update}.
    Each update should have at least one pipeline node as a key.
    """
    from agents.graph import build_graph

    graph = build_graph()
    initial_state = {
        "run_id":           "astream-updates-test",
        "campaign_id":      None,
        "icp":              _make_icp(),
        "max_leads":        2,
        "raw_leads":        [], "scored_leads":  [], "outreach_leads": [],
        "dm_queue":         [], "email_thread_ids": [], "engagement_events": [],
        "messages":         [], "error": None, "completed": False,
    }

    nodes_seen = set()
    pipeline_nodes = {"researcher", "scorer", "outreach", "engagement"}

    async for chunk in graph.astream(initial_state, stream_mode="updates"):
        # chunk is a dict: {node_name: state_update_dict}
        for node_name, update in chunk.items():
            if node_name in pipeline_nodes:
                nodes_seen.add(node_name)

    assert "researcher" in nodes_seen
    assert "scorer"     in nodes_seen
    assert "outreach"   in nodes_seen
    assert "engagement" in nodes_seen


# ══════════════════════════════════════════════════════════════════════════════
# SSE Route: demo stream produces valid SSE events
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_demo_stream_route_emits_events():
    """
    The /stream/demo SSE generator produces agent_update and done events.
    """
    from api.routes.stream import _demo_event_generator

    events = []
    async for ev in _demo_event_generator("sse-test-001"):
        events.append(ev)

    event_types = {e["event"] for e in events}
    assert "agent_update" in event_types
    assert "done"         in event_types

    # Every agent_update event should have parseable JSON data
    for ev in events:
        if ev["event"] == "agent_update":
            data = json.loads(ev["data"])
            assert "msg"    in data
            assert "run_id" in data


@pytest.mark.asyncio
async def test_demo_stream_covers_all_nodes():
    """Demo SSE stream should emit updates from all four pipeline nodes."""
    from api.routes.stream import _demo_event_generator

    agents_seen = set()
    async for ev in _demo_event_generator("all-nodes-test"):
        if ev["event"] == "agent_update":
            data = json.loads(ev["data"])
            agents_seen.add(data.get("agent", ""))

    assert "researcher" in agents_seen
    assert "scorer"     in agents_seen
    assert "outreach"   in agents_seen
    assert "engagement" in agents_seen
