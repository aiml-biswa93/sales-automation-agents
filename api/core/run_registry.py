"""
Run Registry — shared state between POST /leads/research and GET /stream/runs/{id}

Problem this solves:
  - POST /leads/research starts a background graph run and returns 202 immediately
  - GET /stream/runs/{run_id} needs to stream events FROM THAT SAME RUN in real time
  - GET /leads/runs/{run_id} needs to poll the current status

Without a shared registry, the stream route would start a NEW graph run (wrong).
With the registry, the stream route subscribes to the existing run's event log.

Design:
  - RunRecord holds all run metadata + an append-only event log
  - Background task appends SSE event dicts to record.events as the graph runs
  - SSE endpoint reads record.events with a cursor, polling until status == complete
  - No asyncio primitives in RunRecord → safe across event loops (for tests)

Scaling note:
  In multi-process deployments (multiple Uvicorn workers or Docker replicas),
  replace this in-memory dict with Redis pub/sub or a Postgres LISTEN/NOTIFY.
  The RunRecord interface stays the same — only the backend changes.
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional


@dataclass
class RunRecord:
    """
    All state for a single graph run.

    events:  append-only log of SSE event dicts — used by the SSE route
             to replay/stream in real time. Never deleted (supports replay).
    status:  queued → running → complete | failed
    """
    run_id:       str
    status:       str           # queued | running | complete | failed
    icp:          dict
    max_leads:    int
    campaign_id:  Optional[str]
    queued_at:    str

    started_at:       Optional[str] = None
    completed_at:     Optional[str] = None
    leads_found:      int = 0
    qualified_count:  int = 0
    dm_count:         int = 0
    error:            Optional[str] = None

    # Append-only SSE event log — no asyncio primitives (loop-safe for tests)
    events: list = field(default_factory=list)

    def append_event(self, event: dict) -> None:
        self.events.append(event)

    def to_dict(self) -> dict:
        return {
            "id":             self.run_id,
            "status":         self.status,
            "icp":            self.icp,
            "max_leads":      self.max_leads,
            "campaign_id":    self.campaign_id,
            "queued_at":      self.queued_at,
            "started_at":     self.started_at,
            "completed_at":   self.completed_at,
            "leads_found":    self.leads_found,
            "qualified_count":self.qualified_count,
            "dm_count":       self.dm_count,
            "error":          self.error,
        }


# ── Global registry ───────────────────────────────────────────────────────────
# Module-level dict — single source of truth for all in-flight runs.
# Replaced by Redis/Postgres in production multi-process deployments.

_registry: dict[str, RunRecord] = {}


def create_run(
    run_id:      str,
    icp:         dict,
    max_leads:   int,
    campaign_id: Optional[str] = None,
) -> RunRecord:
    record = RunRecord(
        run_id=run_id,
        status="queued",
        icp=icp,
        max_leads=max_leads,
        campaign_id=campaign_id,
        queued_at=datetime.now(timezone.utc).isoformat(),
    )
    _registry[run_id] = record
    return record


def get_run(run_id: str) -> Optional[RunRecord]:
    return _registry.get(run_id)


def list_runs() -> list[RunRecord]:
    return list(_registry.values())


def clear_all() -> None:
    """Clear all runs — used in tests to reset state between test cases."""
    _registry.clear()


# ── SSE event helpers (used by both leads.py and stream.py) ──────────────────

def make_sse(event: str, data: dict) -> dict:
    """Build an SSE event dict that EventSourceResponse can yield."""
    import json
    return {"event": event, "data": json.dumps(data)}
