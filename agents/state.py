"""
Shared Agent State — the data structure that flows through the LangGraph graph.

Every node (Researcher, Scorer, Outreach) reads from and writes to this state.
LangGraph merges updates automatically using the Annotated reducers.

Phase 3: This becomes the backbone of our agent graph.
"""

from typing import TypedDict, Annotated, List, Optional
import operator

from api.models.schemas import Lead, ICPProfile


class AgentState(TypedDict):
    """
    The single source of truth shared across all agents in the graph.

    Fields are appended to (not replaced) using operator.add as the reducer,
    which means each agent node adds its results to the existing list.
    """
    # ── Run metadata ──────────────────────────────────────────────────────────
    run_id: str
    campaign_id: Optional[str]

    # ── Input ─────────────────────────────────────────────────────────────────
    icp: ICPProfile
    max_leads: int

    # ── Researcher output ─────────────────────────────────────────────────────
    raw_leads: Annotated[List[Lead], operator.add]      # appended each run

    # ── Scorer output ─────────────────────────────────────────────────────────
    scored_leads: Annotated[List[Lead], operator.add]   # with .score set

    # ── Outreach output ───────────────────────────────────────────────────────
    outreach_leads: Annotated[List[Lead], operator.add] # with .outreach_copy set

    # ── Messages / logs for SSE stream ────────────────────────────────────────
    messages: Annotated[List[str], operator.add]

    # ── Control ───────────────────────────────────────────────────────────────
    error: Optional[str]
    completed: bool
