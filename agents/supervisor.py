"""
Supervisor Agent — Multi-Campaign Orchestration

The Supervisor sits above the single-campaign pipeline and manages
running MULTIPLE campaigns in parallel using LangGraph's Send API.

Architecture:
                     ┌──────────────┐
                     │  Supervisor  │  (receives N campaign jobs)
                     └──────┬───────┘
                            │  fan_out_campaigns()  [Send API]
              ┌─────────────┼─────────────┐
              ▼             ▼             ▼
        run_campaign  run_campaign  run_campaign   (parallel)
              │             │             │
              └─────────────┼─────────────┘
                            ▼
                     aggregate_results
                            │
                           END

Key LangGraph concepts demonstrated:
  - Send API:   dynamic parallel fan-out at runtime
  - Reducers:   Annotated[List, operator.add] merges parallel writes safely
  - Supervisor: meta-agent that spawns and monitors sub-pipelines

Real-world use: one client may have 3 ICPs to prospect simultaneously
(e.g., VP Sales + CRO + Head of Revenue in different verticals).
The supervisor runs all three in parallel — 3× throughput, same wall time.

Usage:
    from agents.supervisor import build_supervisor_graph

    supervisor = build_supervisor_graph()
    result = await supervisor.ainvoke({
        "supervisor_id": "sup-001",
        "jobs": [
            {"run_id": "r1", "icp": icp1, "max_leads": 5},
            {"run_id": "r2", "icp": icp2, "max_leads": 5},
        ],
        "results": [], "messages": [], "completed": False,
    })
"""

import asyncio
from typing import TypedDict, Annotated, List, Optional
import operator

from langgraph.graph import StateGraph, START, END
from langgraph.types import Send

from api.models.schemas import ICPProfile


# ── Supervisor State ──────────────────────────────────────────────────────────

class CampaignJob(TypedDict):
    """Input spec for a single campaign run."""
    run_id:      str
    campaign_id: Optional[str]
    icp:         ICPProfile
    max_leads:   int


class CampaignResult(TypedDict):
    """Summary returned after each campaign run completes."""
    run_id:           str
    campaign_id:      Optional[str]
    lead_count:       int      # raw leads found
    qualified_count:  int      # leads that passed scoring threshold
    dm_count:         int      # LinkedIn DMs queued
    engagement_count: int      # engagement events detected
    completed:        bool
    error:            Optional[str]


class SupervisorState(TypedDict):
    supervisor_id: str

    # Input: list of campaigns to run
    jobs: List[CampaignJob]

    # current_job is set by Send() for each parallel branch
    # Only populated inside a run_campaign branch — None at supervisor level
    current_job: Optional[CampaignJob]

    # Annotated[List, operator.add] = safe parallel append (no lost writes)
    results:  Annotated[List[CampaignResult], operator.add]
    messages: Annotated[List[str], operator.add]

    completed: bool


# ── Nodes ─────────────────────────────────────────────────────────────────────

async def supervisor_node(state: SupervisorState) -> dict:
    """
    Entry node: logs what's about to happen.
    Real work happens in run_campaign nodes (dispatched via Send).
    """
    jobs = state["jobs"]
    return {
        "messages": [
            f"[Supervisor] Starting {len(jobs)} campaign(s) in parallel — "
            f"run IDs: {[j['run_id'] for j in jobs]}"
        ]
    }


async def run_campaign_node(state: SupervisorState) -> dict:
    """
    Worker node: runs the full researcher→scorer→outreach→engagement pipeline
    for one campaign job.

    Called in PARALLEL for each job via the Send API.
    Results are merged back into SupervisorState via the operator.add reducer.
    """
    from agents.graph import build_graph

    job = state.get("current_job")
    if not job:
        return {
            "results":  [{"run_id": "unknown", "error": "No job in state", "completed": False,
                          "lead_count": 0, "qualified_count": 0, "dm_count": 0,
                          "engagement_count": 0, "campaign_id": None}],
            "messages": ["[Supervisor] ⚠ run_campaign called with no current_job"],
        }

    run_id      = job["run_id"]
    campaign_id = job.get("campaign_id")
    icp         = job["icp"]
    max_leads   = job.get("max_leads", 5)

    messages = [f"[Supervisor] 🚀 Campaign '{campaign_id or run_id}' started (max {max_leads} leads)"]

    try:
        graph = build_graph()           # no checkpointer here — supervisor owns that
        agent_state = {
            "run_id":           run_id,
            "campaign_id":      campaign_id,
            "icp":              icp,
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
        final = await graph.ainvoke(agent_state)

        result: CampaignResult = {
            "run_id":           run_id,
            "campaign_id":      campaign_id,
            "lead_count":       len(final.get("raw_leads",        [])),
            "qualified_count":  len(final.get("scored_leads",     [])),
            "dm_count":         len(final.get("dm_queue",         [])),
            "engagement_count": len(final.get("engagement_events", [])),
            "completed":        True,
            "error":            final.get("error"),
        }
        messages.append(
            f"[Supervisor] ✅ Campaign '{campaign_id or run_id}' done — "
            f"{result['qualified_count']} qualified leads, "
            f"{result['dm_count']} DMs queued."
        )

    except Exception as exc:
        result: CampaignResult = {
            "run_id":          run_id,
            "campaign_id":     campaign_id,
            "lead_count":      0,
            "qualified_count": 0,
            "dm_count":        0,
            "engagement_count":0,
            "completed":       False,
            "error":           str(exc),
        }
        messages.append(f"[Supervisor] ❌ Campaign '{campaign_id or run_id}' failed: {exc}")

    return {"results": [result], "messages": messages}


async def aggregate_results_node(state: SupervisorState) -> dict:
    """
    Final node: summarise across all completed campaigns.
    Runs after ALL parallel run_campaign branches finish.
    """
    results   = state.get("results", [])
    total_leads  = sum(r["lead_count"]      for r in results)
    total_qual   = sum(r["qualified_count"] for r in results)
    total_dms    = sum(r["dm_count"]        for r in results)
    total_eng    = sum(r["engagement_count"]for r in results)
    failed       = [r for r in results if r.get("error")]

    summary = (
        f"[Supervisor] 📊 All campaigns complete — "
        f"{len(results)} runs | {total_qual}/{total_leads} qualified | "
        f"{total_dms} DMs queued | {total_eng} engagement events"
    )
    if failed:
        summary += f" | ⚠ {len(failed)} failed: {[r['run_id'] for r in failed]}"

    return {
        "messages":  [summary],
        "completed": True,
    }


# ── Fan-out edge function (Send API) ──────────────────────────────────────────

def fan_out_campaigns(state: SupervisorState) -> list[Send]:
    """
    Conditional edge function: returns one Send per job.

    LangGraph executes all Sends in PARALLEL — each one:
      1. Sets state["current_job"] to the job dict
      2. Calls run_campaign_node
      3. Merges return values back via operator.add reducers

    This is the idiomatic LangGraph pattern for parallel subgraph fan-out.
    """
    return [
        Send("run_campaign", {**state, "current_job": job})
        for job in state["jobs"]
    ]


# ── Graph builder ─────────────────────────────────────────────────────────────

def build_supervisor_graph(checkpointer=None) -> StateGraph:
    """
    Build and compile the supervisor graph.

    Args:
        checkpointer: Optional AsyncSqliteSaver for persistence.
                      Pass via `async with get_checkpointer() as cp`.

    Graph structure:
        START → supervisor → [fan_out → run_campaign×N (parallel)] → aggregate → END
    """
    builder = StateGraph(SupervisorState)

    builder.add_node("supervisor",        supervisor_node)
    builder.add_node("run_campaign",      run_campaign_node)
    builder.add_node("aggregate_results", aggregate_results_node)

    # Entry point
    builder.add_edge(START, "supervisor")

    # Fan-out: supervisor → N parallel run_campaign branches via Send API
    builder.add_conditional_edges(
        "supervisor",
        fan_out_campaigns,
        ["run_campaign"],          # declare the possible target node(s)
    )

    # After ALL parallel branches finish → aggregate
    builder.add_edge("run_campaign", "aggregate_results")
    builder.add_edge("aggregate_results", END)

    return builder.compile(checkpointer=checkpointer)
