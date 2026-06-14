"""
Sales Agent Graph — LangGraph Orchestration

Full pipeline:
  START
    → researcher_node   (LinkedIn search + Proxycurl enrichment)
    → scorer_node       (ICP fit scoring 0–100)
    → [conditional]
        if leads qualify → outreach_node  (email + LinkedIn DM copy)
                         → engagement_node (Gmail reply scan + follow-up drafts)
        if no leads      → END early
    → END

Streaming:
  graph.astream_events(state, version="v2") yields per-node, per-token events.
  FastAPI /stream/runs/{run_id} forwards these as SSE to the client browser.

Human-in-the-loop (Phase 5 addition):
  LinkedIn DMs are queued at GET /linkedin-queue — a human approves
  before any message goes out on LinkedIn.
"""

from langgraph.graph import StateGraph, START, END

from agents.state import AgentState
from agents.researcher  import researcher_node
from agents.scorer      import scorer_node
from agents.outreach    import outreach_node
from agents.engagement  import engagement_node


# ── Conditional routing ───────────────────────────────────────────────────────

def route_after_scoring(state: AgentState) -> str:
    """Skip outreach + engagement if scorer found no qualified leads."""
    if not state.get("scored_leads"):
        return "end_early"
    return "outreach"


def route_after_outreach(state: AgentState) -> str:
    """
    Always run engagement after outreach to catch any replies that came in
    while the research/outreach pipeline was running.
    """
    return "engagement"


# ── Graph builder ─────────────────────────────────────────────────────────────

def build_graph() -> StateGraph:
    """
    Compile and return the full sales agent graph.

    Usage:
        graph = build_graph()

        # Single invocation (blocking)
        result = await graph.ainvoke(initial_state)

        # Streaming (token-by-token, piped to SSE)
        async for event in graph.astream_events(initial_state, version="v2"):
            yield event
    """
    builder = StateGraph(AgentState)

    # ── Register nodes ────────────────────────────────────────────────────────
    builder.add_node("researcher",  researcher_node)
    builder.add_node("scorer",      scorer_node)
    builder.add_node("outreach",    outreach_node)
    builder.add_node("engagement",  engagement_node)

    # ── Wire edges ────────────────────────────────────────────────────────────
    builder.add_edge(START, "researcher")
    builder.add_edge("researcher", "scorer")

    builder.add_conditional_edges(
        "scorer",
        route_after_scoring,
        {
            "outreach":  "outreach",
            "end_early": END,
        },
    )

    builder.add_conditional_edges(
        "outreach",
        route_after_outreach,
        {"engagement": "engagement"},
    )

    builder.add_edge("engagement", END)

    return builder.compile()


# Singleton — import this in FastAPI routes
sales_agent_graph = build_graph()
