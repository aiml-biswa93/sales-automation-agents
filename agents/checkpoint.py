"""
Checkpoint Manager — LangGraph Persistence Layer

SqliteSaver gives every graph run a persistent thread so:
  1. Runs survive FastAPI restarts (state is on disk, not in RAM)
  2. You can inspect mid-run state via thread_id at any time
  3. Failed runs can be resumed from the last good checkpoint
  4. The dashboard can query historical runs

Dev mode:  checkpoints.db lives in the project root
Prod mode: set CHECKPOINT_DB_PATH=/data/checkpoints.db (Docker volume)

Usage (in FastAPI route):
    from agents.checkpoint import get_config, get_checkpointer
    async with get_checkpointer() as cp:
        graph = build_graph(checkpointer=cp)
        result = await graph.ainvoke(state, config=get_config(run_id))

Usage (inspect a past run):
    async with get_checkpointer() as cp:
        snapshots = [s async for s in cp.alist(get_config(run_id))]
        latest = snapshots[0]
        print(latest.metadata)
"""

import os
from contextlib import asynccontextmanager
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver


# ── Config ────────────────────────────────────────────────────────────────────

DB_PATH = os.getenv("CHECKPOINT_DB_PATH", "checkpoints.db")


def get_config(thread_id: str) -> dict:
    """
    Build the LangGraph run config for a given thread (run_id).
    Pass this as `config=` to graph.ainvoke() / graph.astream_events().

    The thread_id is the key that lets the checkpointer identify
    which run's state to save/resume.
    """
    return {"configurable": {"thread_id": thread_id}}


@asynccontextmanager
async def get_checkpointer():
    """
    Async context manager that yields an open AsyncSqliteSaver.

    Example:
        async with get_checkpointer() as cp:
            graph = build_graph(checkpointer=cp)
            result = await graph.ainvoke(state, config=get_config(run_id))
    """
    async with AsyncSqliteSaver.from_conn_string(DB_PATH) as checkpointer:
        yield checkpointer


async def get_run_snapshots(run_id: str) -> list[dict]:
    """
    Return all checkpoints for a run, newest first.
    Useful for debugging, dashboards, and run history.
    """
    async with get_checkpointer() as cp:
        snapshots = []
        async for snapshot in cp.alist(get_config(run_id)):
            snapshots.append({
                "step":     snapshot.metadata.get("step"),
                "writes":   snapshot.metadata.get("writes", {}),
                "node":     snapshot.metadata.get("source"),
                "ts":       str(snapshot.ts) if hasattr(snapshot, "ts") else None,
            })
        return snapshots
