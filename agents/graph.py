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

Checkpointing (Phase 4):
  Pass an AsyncSqliteSaver to build_graph(checkpointer=cp).
  Every node transition is saved to checkpoints.db.
  Runs survive restarts and can be resumed by thread_id (= run_id).

Streaming (Phase 4 → FastAPI SSE):
  graph.astream_events(state, config=get_config(run_id), version="v2")
  yields structured events for every node start/end/token.
  FastAPI /stream/runs/{run_id} forwards these as SSE to the browser.

Human-in-the-loop:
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

def build_graph(checkpointer=None):
    """
    Compile and return the full sales agent graph.

    Args:
        checkpointer: Optional AsyncSqliteSaver (from agents.checkpoint).
                      When provided, every node transition is persisted to disk.
                      Runs can be resumed by passing the same thread_id (run_id).

    Usage:
        # Without checkpointing (tests / quick runs)
        graph = build_graph()
        result = await graph.ainvoke(state)

        # With checkpointing (FastAPI production)
        async with get_checkpointer() as cp:
            graph = build_graph(checkpointer=cp)
            result = await graph.ainvoke(state, config=get_config(run_id))

        # Streaming to SSE (Phase 4 FastAPI route)
        async with get_checkpointer() as cp:
            graph = build_graph(checkpointer=cp)
            async for event in graph.astream_events(state, config=get_config(run_id), version="v2"):
                yield sse_from_event(event)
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

    return builder.compile(checkpointer=checkpointer)


# Singleton without checkpointer — for tests and quick imports
# FastAPI routes build their own with checkpointer=cp inside the async context
sales_agent_graph = build_graph()
