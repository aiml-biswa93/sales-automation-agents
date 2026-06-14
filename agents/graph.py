"""
Main LangGraph Agent Graph

Defines the multi-agent orchestration pipeline:

  START → researcher_node → scorer_node → outreach_node → END

Each node reads from AgentState, does its work, and returns a partial
state update. LangGraph merges updates using the Annotated reducers in state.py.

Phase 4: Add conditional edges (e.g. skip outreach if no qualified leads).
Phase 5: Add human-in-the-loop checkpointing.
"""

from langgraph.graph import StateGraph, START, END

from agents.state import AgentState
from agents.researcher import researcher_node
from agents.scorer import scorer_node
from agents.outreach import outreach_node


def should_continue_to_outreach(state: AgentState) -> str:
    """
    Conditional edge: only run outreach if we have qualified leads.
    Returns the name of the next node to execute.
    """
    if not state.get("scored_leads"):
        return "end_early"
    return "outreach"


def build_graph() -> StateGraph:
    """
    Construct and compile the sales agent graph.

    Returns a compiled LangGraph that can be invoked with:
        result = await graph.ainvoke(initial_state)

    Or streamed token-by-token with:
        async for event in graph.astream_events(initial_state, version="v2"):
            yield event
    """
    builder = StateGraph(AgentState)

    # ── Add nodes ─────────────────────────────────────────────────────────────
    builder.add_node("researcher", researcher_node)
    builder.add_node("scorer",     scorer_node)
    builder.add_node("outreach",   outreach_node)

    # ── Add edges ─────────────────────────────────────────────────────────────
    builder.add_edge(START, "researcher")
    builder.add_edge("researcher", "scorer")

    # Conditional: skip outreach if scorer found nothing worth pursuing
    builder.add_conditional_edges(
        "scorer",
        should_continue_to_outreach,
        {
            "outreach":  "outreach",
            "end_early": END,
        },
    )
    builder.add_edge("outreach", END)

    return builder.compile()


# Singleton graph instance — import this in FastAPI routes
sales_agent_graph = build_graph()
