"""
Shared Agent State

Every node in the LangGraph graph reads from and writes to this TypedDict.
Annotated[List, operator.add] means each node APPENDS — never overwrites —
so parallel nodes can safely write to the same field simultaneously.
"""

from typing import TypedDict, Annotated, List, Optional
import operator
from api.models.schemas import Lead, ICPProfile


class DMQueueItem(TypedDict):
    queue_id: str
    lead_id: str
    linkedin_url: str
    recipient_name: str
    recipient_title: str
    recipient_company: str
    message_copy: str
    campaign_id: Optional[str]
    status: str


class EngagementEvent(TypedDict):
    event_type: str          # 'email_reply' | 'email_opened' | 'dm_replied'
    lead_id: str
    lead_name: str
    channel: str             # 'gmail' | 'linkedin'
    snippet: str
    thread_id: Optional[str]
    detected_at: str


class AgentState(TypedDict):
    # ── Run metadata ──────────────────────────────────────────────────────────
    run_id: str
    campaign_id: Optional[str]

    # ── Input ─────────────────────────────────────────────────────────────────
    icp: ICPProfile
    max_leads: int

    # ── Researcher output (LinkedIn enriched) ─────────────────────────────────
    raw_leads: Annotated[List[Lead], operator.add]

    # ── Scorer output ─────────────────────────────────────────────────────────
    scored_leads: Annotated[List[Lead], operator.add]

    # ── Outreach output ───────────────────────────────────────────────────────
    outreach_leads: Annotated[List[Lead], operator.add]

    # ── LinkedIn DM queue (pending human approval) ────────────────────────────
    dm_queue: Annotated[List[DMQueueItem], operator.add]

    # ── Gmail thread IDs (for reply tracking) ────────────────────────────────
    email_thread_ids: Annotated[List[str], operator.add]

    # ── Engagement events (replies, opens) ───────────────────────────────────
    engagement_events: Annotated[List[EngagementEvent], operator.add]

    # ── SSE log messages ──────────────────────────────────────────────────────
    messages: Annotated[List[str], operator.add]

    # ── Control ───────────────────────────────────────────────────────────────
    error: Optional[str]
    completed: bool
