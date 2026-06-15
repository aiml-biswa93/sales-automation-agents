"""
Phase 3 Tests — LangGraph Agent Pipeline

Tests the full multi-node graph end-to-end in dev mode (zero API keys needed).
Also tests each node individually for unit-level confidence.

Run: pytest tests/test_agents.py -v
"""

import pytest
import asyncio
from api.models.schemas import ICPProfile, Lead, LeadStatus


# ── Helpers ───────────────────────────────────────────────────────────────────

def _make_icp(**overrides) -> ICPProfile:
    defaults = dict(
        industry="SaaS",
        company_size_min=10,
        company_size_max=500,
        job_titles=["VP Sales", "CRO", "Head of Revenue"],
        geography=["United States"],
        keywords=["outbound", "pipeline"],
    )
    return ICPProfile(**{**defaults, **overrides})


def _make_lead(**overrides) -> Lead:
    defaults = dict(
        first_name="Emma",
        last_name="Larsson",
        company="NexGen",
        job_title="VP Sales",
        industry="SaaS",
        company_size=120,
        email="emma.larsson@nexgen.com",
        linkedin_url="https://linkedin.com/in/emma-larsson-revenue",
        score=None,
    )
    return Lead(**{**defaults, **overrides})


def _base_state(icp=None, max_leads=3):
    return {
        "run_id":           "test-run-001",
        "campaign_id":      "camp-test",
        "icp":              icp or _make_icp(),
        "max_leads":        max_leads,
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


# ══════════════════════════════════════════════════════════════════════════════
# Full Graph: end-to-end
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_full_pipeline_dev_mode():
    """Full graph.ainvoke() completes successfully with zero credentials."""
    from agents.graph import build_graph
    graph = build_graph()
    result = await graph.ainvoke(_base_state(max_leads=3))

    # Graph finished cleanly
    assert result["completed"] is True
    assert result["error"] is None

    # All four pipeline stages produced output
    assert len(result["raw_leads"])      >= 1
    assert len(result["scored_leads"])   >= 1
    assert len(result["outreach_leads"]) >= 1
    assert len(result["engagement_events"]) >= 1

    # SSE log has messages from every node
    msgs = " ".join(result["messages"])
    assert "[Researcher]" in msgs
    assert "[Scorer]"     in msgs
    assert "[Outreach]"   in msgs
    assert "[Engagement]" in msgs


@pytest.mark.asyncio
async def test_full_pipeline_lead_count_respected():
    """max_leads=2 means at most 2 raw leads come out of researcher."""
    from agents.graph import build_graph
    graph = build_graph()
    result = await graph.ainvoke(_base_state(max_leads=2))
    assert len(result["raw_leads"]) <= 2


@pytest.mark.asyncio
async def test_full_pipeline_dm_queue_all_pending():
    """Every DM in the queue must start as pending_approval — never auto-sent."""
    from agents.graph import build_graph
    graph = build_graph()
    result = await graph.ainvoke(_base_state(max_leads=5))
    for dm in result["dm_queue"]:
        assert dm["status"] == "pending_approval", (
            f"DM for {dm['recipient_name']} has status '{dm['status']}' — must be pending_approval"
        )


@pytest.mark.asyncio
async def test_full_pipeline_outreach_copy_contains_name():
    """Each lead's email copy should address them by first name."""
    from agents.graph import build_graph
    graph = build_graph()
    result = await graph.ainvoke(_base_state(max_leads=3))
    for lead in result["outreach_leads"]:
        assert lead.first_name in (lead.outreach_copy or ""), (
            f"outreach_copy for {lead.first_name} {lead.last_name} doesn't mention their first name"
        )


@pytest.mark.asyncio
async def test_full_pipeline_dm_copy_under_300_chars():
    """LinkedIn DM copy must be ≤ 300 characters (platform limit)."""
    from agents.graph import build_graph
    graph = build_graph()
    result = await graph.ainvoke(_base_state(max_leads=5))
    for dm in result["dm_queue"]:
        assert len(dm["message_copy"]) <= 300, (
            f"DM for {dm['recipient_name']} is {len(dm['message_copy'])} chars (limit 300)"
        )


# ══════════════════════════════════════════════════════════════════════════════
# Researcher Node (unit)
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_researcher_node_returns_leads():
    from agents.researcher import researcher_node
    state = _base_state(max_leads=4)
    result = await researcher_node(state)
    leads = result["raw_leads"]
    assert len(leads) == 4
    for lead in leads:
        assert isinstance(lead, Lead)
        assert lead.first_name
        assert lead.company
        assert lead.job_title


@pytest.mark.asyncio
async def test_researcher_node_leads_have_linkedin_url():
    from agents.researcher import researcher_node
    state = _base_state(max_leads=3)
    result = await researcher_node(state)
    for lead in result["raw_leads"]:
        assert lead.linkedin_url, f"{lead.first_name} {lead.last_name} missing linkedin_url"
        assert "linkedin.com/in/" in lead.linkedin_url


@pytest.mark.asyncio
async def test_researcher_node_messages_logged():
    from agents.researcher import researcher_node
    result = await researcher_node(_base_state())
    msgs = " ".join(result["messages"])
    assert "[Researcher]" in msgs
    assert "Research complete" in msgs or "research complete" in msgs.lower()


# ══════════════════════════════════════════════════════════════════════════════
# Scorer Node (unit)
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_scorer_node_scores_range():
    from agents.scorer import scorer_node
    leads = [_make_lead(job_title=t) for t in ["VP Sales", "CRO", "Account Executive"]]
    state = {**_base_state(), "raw_leads": leads}
    result = await scorer_node(state)
    for lead in result["scored_leads"]:
        assert 0 <= (lead.score or 0) <= 100


@pytest.mark.asyncio
async def test_scorer_node_filters_low_scores():
    """Leads with low-signal titles should be filtered out (< 60)."""
    from agents.scorer import scorer_node
    leads = [
        _make_lead(job_title="Junior SDR", industry="Other", company_size=3),
    ]
    state = {**_base_state(), "raw_leads": leads}
    result = await scorer_node(state)
    # Junior SDR with wrong industry/size should score below 60
    assert len(result["scored_leads"]) == 0


@pytest.mark.asyncio
async def test_scorer_node_cro_scores_highest():
    """CRO title should outscore VP. Leads are mutated in-place by scorer_node."""
    from agents.scorer import scorer_node
    cro = _make_lead(job_title="CRO",      first_name="A", last_name="1")
    vp  = _make_lead(job_title="VP Sales", first_name="B", last_name="2")
    state = {**_base_state(), "raw_leads": [cro, vp]}
    await scorer_node(state)
    # scorer mutates lead.score in-place
    assert (cro.score or 0) >= (vp.score or 0)


@pytest.mark.asyncio
async def test_scorer_node_sorted_desc():
    """scored_leads must come back sorted highest score first."""
    from agents.scorer import scorer_node
    leads = [_make_lead(job_title=t, first_name=str(i), last_name="X")
             for i, t in enumerate(["Account Executive", "CRO", "VP Sales"])]
    state = {**_base_state(), "raw_leads": leads}
    result = await scorer_node(state)
    scores = [l.score or 0 for l in result["scored_leads"]]
    assert scores == sorted(scores, reverse=True)


@pytest.mark.asyncio
async def test_scorer_node_status_set():
    """scorer_node sets lead.status = SCORED on every lead it processes."""
    from agents.scorer import scorer_node
    lead = _make_lead()
    state = {**_base_state(), "raw_leads": [lead]}
    await scorer_node(state)
    # Lead object is mutated in-place
    assert lead.status == LeadStatus.SCORED


# ══════════════════════════════════════════════════════════════════════════════
# Outreach Node (unit)
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_outreach_node_produces_copy():
    from agents.outreach import outreach_node
    lead = _make_lead(score=86.0)
    lead.status = LeadStatus.SCORED
    state = {**_base_state(), "scored_leads": [lead]}
    result = await outreach_node(state)
    assert len(result["outreach_leads"]) == 1
    out_lead = result["outreach_leads"][0]
    assert out_lead.outreach_copy
    assert "SUBJECT:" in out_lead.outreach_copy
    assert out_lead.first_name in out_lead.outreach_copy


@pytest.mark.asyncio
async def test_outreach_node_queues_dm():
    from agents.outreach import outreach_node
    lead = _make_lead(score=86.0)
    state = {**_base_state(), "scored_leads": [lead]}
    result = await outreach_node(state)
    assert len(result["dm_queue"]) == 1
    dm = result["dm_queue"][0]
    assert dm["status"]       == "pending_approval"
    assert dm["recipient_name"] == "Emma Larsson"
    assert dm["linkedin_url"] == lead.linkedin_url
    assert len(dm["message_copy"]) <= 300


@pytest.mark.asyncio
async def test_outreach_node_empty_leads():
    from agents.outreach import outreach_node
    state = {**_base_state(), "scored_leads": []}
    result = await outreach_node(state)
    assert result["outreach_leads"] == []
    assert result["dm_queue"]       == []


@pytest.mark.asyncio
async def test_outreach_node_no_linkedin_url_skips_dm():
    """A lead without a LinkedIn URL should get email copy but no DM."""
    from agents.outreach import outreach_node
    lead = _make_lead(score=90.0, linkedin_url=None)
    state = {**_base_state(), "scored_leads": [lead]}
    result = await outreach_node(state)
    assert len(result["outreach_leads"]) == 1
    assert len(result["dm_queue"])       == 0


# ══════════════════════════════════════════════════════════════════════════════
# Engagement Node (unit)
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_engagement_node_dev_mode_returns_event():
    from agents.engagement import engagement_node
    lead = _make_lead(score=86.0)
    lead.outreach_copy = "SUBJECT: Test\n\nHi Emma..."
    state = {**_base_state(), "outreach_leads": [lead]}
    result = await engagement_node(state)
    assert result["completed"] is True
    assert len(result["engagement_events"]) >= 1


@pytest.mark.asyncio
async def test_engagement_node_event_structure():
    """Each engagement event must have required keys."""
    from agents.engagement import engagement_node
    lead = _make_lead(score=86.0)
    state = {**_base_state(), "outreach_leads": [lead]}
    result = await engagement_node(state)
    required_keys = {"event_type", "lead_id", "lead_name", "channel", "snippet", "thread_id", "detected_at"}
    for event in result["engagement_events"]:
        missing = required_keys - set(event.keys())
        assert not missing, f"Event missing keys: {missing}"


@pytest.mark.asyncio
async def test_engagement_node_simulated_reply_references_lead():
    """Dev-mode simulated reply should reference the first outreach lead."""
    from agents.engagement import engagement_node
    lead = _make_lead(score=86.0, first_name="Sarah", company="Acme")
    state = {**_base_state(), "outreach_leads": [lead]}
    result = await engagement_node(state)
    event = result["engagement_events"][0]
    assert "Sarah" in event["lead_name"]


@pytest.mark.asyncio
async def test_engagement_node_messages_logged():
    from agents.engagement import engagement_node
    state = {**_base_state(), "outreach_leads": [_make_lead()]}
    result = await engagement_node(state)
    msgs = " ".join(result["messages"])
    assert "[Engagement]" in msgs


# ══════════════════════════════════════════════════════════════════════════════
# Graph Structure
# ══════════════════════════════════════════════════════════════════════════════

def test_graph_builds_without_error():
    from agents.graph import build_graph
    graph = build_graph()
    assert graph is not None


def test_graph_has_correct_nodes():
    """Verify the compiled graph exposes all four expected nodes."""
    from agents.graph import build_graph
    graph = build_graph()
    # LangGraph compiled graph exposes nodes via .nodes dict
    node_names = set(graph.nodes.keys())
    assert "researcher" in node_names
    assert "scorer"     in node_names
    assert "outreach"   in node_names
    assert "engagement" in node_names
