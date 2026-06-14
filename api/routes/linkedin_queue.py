"""
LinkedIn DM Approval Queue — FastAPI Route

The Outreach agent drafts LinkedIn DMs but NEVER sends them automatically.
This route is the human control panel:

  GET  /linkedin-queue              → see all pending DMs
  GET  /linkedin-queue/{queue_id}   → see one DM in full
  POST /linkedin-queue/{queue_id}/approve  → approve (optionally edit copy)
  POST /linkedin-queue/{queue_id}/reject   → reject with reason
  GET  /linkedin-queue/export       → export approved DMs as copy-paste list

Why this matters for clients:
  • They stay in full control — nothing goes out without their approval
  • They can edit the AI copy before approving
  • It's the 'wow' demo: AI drafts 50 personalised DMs, you approve in 5 minutes
"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime

router = APIRouter()

# Shared in-memory queue — in Phase 5 this syncs with linkedin_server.py's queue
# via a proper DB. For now both use this module's list.
_dm_queue: list[dict] = []


# ── Models ────────────────────────────────────────────────────────────────────

class ApproveRequest(BaseModel):
    edited_copy: Optional[str] = None   # if None, use original agent-written copy


class RejectRequest(BaseModel):
    reason: str = "Not a good fit"


class DMQueueItem(BaseModel):
    queue_id: str
    lead_id: str
    linkedin_url: str
    recipient_name: str
    recipient_title: str
    recipient_company: str
    message_copy: str
    campaign_id: Optional[str]
    status: str                          # pending_approval | approved | rejected | sent
    created_at: str
    approved_at: Optional[str]
    sent_at: Optional[str]
    rejection_reason: Optional[str] = None


# ── Routes ────────────────────────────────────────────────────────────────────

@router.get("", response_model=List[DMQueueItem])
async def list_dm_queue(
    status: Optional[str] = Query(None, description="Filter: pending_approval | approved | rejected | sent"),
    campaign_id: Optional[str] = Query(None),
):
    """
    List all DMs in the approval queue.
    Default shows everything. Filter by status or campaign_id.

    Typical client workflow:
      1. Call GET /linkedin-queue?status=pending_approval
      2. Review each DM
      3. Call POST /linkedin-queue/{id}/approve (with optional edits)
      4. Copy approved messages from GET /linkedin-queue/export
    """
    items = _dm_queue
    if status:
        items = [d for d in items if d["status"] == status]
    if campaign_id:
        items = [d for d in items if d.get("campaign_id") == campaign_id]
    return items


@router.get("/export")
async def export_approved_dms(campaign_id: Optional[str] = Query(None)):
    """
    Export all approved DMs as a structured list ready to copy-paste into LinkedIn.

    Returns each DM with: recipient LinkedIn URL + final message copy.
    This is the 'send kit' the client uses to paste into LinkedIn manually.
    """
    items = [d for d in _dm_queue if d["status"] == "approved"]
    if campaign_id:
        items = [d for d in items if d.get("campaign_id") == campaign_id]

    return {
        "count": len(items),
        "export": [
            {
                "step":         i + 1,
                "open_url":     d["linkedin_url"],
                "send_to":      d["recipient_name"],
                "company":      d["recipient_company"],
                "message":      d["message_copy"],
                "instructions": "Open the LinkedIn URL → Click Message → Paste the message → Send",
            }
            for i, d in enumerate(items)
        ],
    }


@router.get("/stats")
async def queue_stats():
    """Dashboard summary of the DM queue."""
    total     = len(_dm_queue)
    pending   = sum(1 for d in _dm_queue if d["status"] == "pending_approval")
    approved  = sum(1 for d in _dm_queue if d["status"] == "approved")
    rejected  = sum(1 for d in _dm_queue if d["status"] == "rejected")
    sent      = sum(1 for d in _dm_queue if d["status"] == "sent")
    return {
        "total": total, "pending_approval": pending,
        "approved": approved, "rejected": rejected, "sent": sent,
    }


@router.get("/{queue_id}", response_model=DMQueueItem)
async def get_dm(queue_id: str):
    """Get a single DM from the queue by ID."""
    item = next((d for d in _dm_queue if d["queue_id"] == queue_id), None)
    if not item:
        raise HTTPException(status_code=404, detail=f"DM {queue_id} not found")
    return item


@router.post("/{queue_id}/approve")
async def approve_dm(queue_id: str, body: ApproveRequest):
    """
    Approve a DM — optionally with edited copy.
    Sets status to 'approved'. The export endpoint includes it in the send kit.
    """
    item = next((d for d in _dm_queue if d["queue_id"] == queue_id), None)
    if not item:
        raise HTTPException(status_code=404, detail=f"DM {queue_id} not found")
    if item["status"] not in ("pending_approval",):
        raise HTTPException(status_code=400, detail=f"DM is already {item['status']}")

    item["status"]      = "approved"
    item["approved_at"] = datetime.utcnow().isoformat()
    if body.edited_copy:
        item["message_copy"] = body.edited_copy

    return {
        "status":       "approved",
        "queue_id":     queue_id,
        "recipient":    item["recipient_name"],
        "message_copy": item["message_copy"],
    }


@router.post("/{queue_id}/reject")
async def reject_dm(queue_id: str, body: RejectRequest):
    """Reject a DM. It stays in the queue for audit but won't appear in the export."""
    item = next((d for d in _dm_queue if d["queue_id"] == queue_id), None)
    if not item:
        raise HTTPException(status_code=404, detail=f"DM {queue_id} not found")

    item["status"]           = "rejected"
    item["rejection_reason"] = body.reason
    return {"status": "rejected", "queue_id": queue_id, "reason": body.reason}


@router.post("/{queue_id}/mark-sent")
async def mark_sent(queue_id: str):
    """Mark a DM as sent after you've manually sent it on LinkedIn."""
    item = next((d for d in _dm_queue if d["queue_id"] == queue_id), None)
    if not item:
        raise HTTPException(status_code=404, detail=f"DM {queue_id} not found")
    if item["status"] != "approved":
        raise HTTPException(status_code=400, detail="Only approved DMs can be marked as sent")

    item["status"]  = "sent"
    item["sent_at"] = datetime.utcnow().isoformat()
    return {"status": "sent", "queue_id": queue_id, "sent_at": item["sent_at"]}


# ── Internal helper (called by linkedin_server.py and outreach agent) ─────────

def add_to_queue(item: dict):
    """Add a DM item directly from the outreach agent (bypasses MCP)."""
    _dm_queue.append(item)
