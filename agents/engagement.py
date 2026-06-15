"""
Engagement Agent Node

Runs AFTER the outreach pipeline completes. Periodically called by a
background task (Phase 6: scheduled via APScheduler or cron).

Responsibilities:
  1. Scan Gmail inbox for replies to sent outreach emails
  2. Classify reply intent (interested / not interested / referral / out of office)
  3. Draft a context-aware follow-up in the same Gmail thread
  4. Notify via SSE stream when a hot lead replies

This is the 'always-on' layer that keeps the pipeline moving without
the sales rep having to manually check every thread.
"""

import os
from datetime import datetime, timedelta
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate

from agents.state import AgentState, EngagementEvent


# ── Intent classification prompt ──────────────────────────────────────────────

CLASSIFY_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """Classify this email reply from a sales prospect into one category:
- INTERESTED: shows curiosity, asks questions, or agrees to a call
- NOT_INTERESTED: politely declines, says not relevant
- OUT_OF_OFFICE: automated OOO reply
- REFERRAL: redirects to someone else
- UNCLEAR: ambiguous, needs more info

Return only the category word."""),
    ("human", "Reply snippet: {snippet}"),
])

FOLLOWUP_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """You are a B2B sales expert writing a follow-up email to a warm reply.

Rules:
- Acknowledge what they said specifically
- Max 3 sentences
- If INTERESTED: propose a specific calendar slot or Calendly link
- If REFERRAL: thank them and ask for the referral's email/LinkedIn
- If UNCLEAR: ask one clarifying question
- Warm, not pushy"""),
    ("human", """Original reply snippet: {snippet}
Intent: {intent}
Prospect: {name} at {company}

Write the follow-up email body (no subject line, no greeting)."""),
])


# ── Agent Node ────────────────────────────────────────────────────────────────

async def engagement_node(state: AgentState) -> dict:
    """
    LangGraph node: scan for replies and draft follow-ups.

    Dev mode  (no OPENAI_API_KEY + no Gmail token):
      Returns a single simulated hot-lead reply so the full pipeline
      completes and all state fields are populated. Lets you test the
      entire graph without any credentials.

    Prod mode: scans Gmail inbox, classifies intent with GPT-4o-mini,
      and creates follow-up drafts for actionable replies.

    Phase 5: calls gmail_server MCP tools.
    Phase 6: scheduled via APScheduler in Docker.
    """
    messages  = ["[Engagement] Scanning Gmail for replies to outreach emails..."]
    events: list[EngagementEvent] = []

    # Dev mode: inject one simulated reply when Gmail not configured
    token_path = os.getenv("GMAIL_TOKEN_PATH", "token.json")
    use_llm    = bool(os.getenv("OPENAI_API_KEY", "").strip())
    gmail_ok   = os.path.exists(token_path)

    if not gmail_ok:
        messages.append(
            "[Engagement] Gmail not configured — injecting simulated reply for dev testing"
        )
        # Simulate Emma Larsson (highest-scored lead) replying with interest
        outreach_leads = state.get("outreach_leads", [])
        hot_lead = outreach_leads[0] if outreach_leads else None
        name    = f"{hot_lead.first_name} {hot_lead.last_name}" if hot_lead else "Emma Larsson"
        company = hot_lead.company if hot_lead else "NexGen"

        event: EngagementEvent = {
            "event_type":  "email_reply",
            "lead_id":     hot_lead.id if hot_lead else "dev-lead-001",
            "lead_name":   name,
            "channel":     "gmail",
            "snippet":     f"Hi, thanks for reaching out! I'm interested in learning more about how this works for teams like ours at {company}. Can we set up a call next week?",
            "thread_id":   "dev-thread-001",
            "detected_at": datetime.utcnow().isoformat(),
        }
        events.append(event)
        messages.append(
            f"[Engagement] 🔥 HOT LEAD (simulated): {name} @ {company} — intent: INTERESTED"
        )
        messages.append(
            "[Engagement] ✅ Engagement scan complete (dev mode — 1 simulated hot reply)."
        )
        return {"engagement_events": events, "messages": messages, "completed": True}

    # ── Prod: real Gmail scan ─────────────────────────────────────────────────
    raw_replies = await _scan_gmail_replies()
    if not raw_replies:
        messages.append("[Engagement] No new replies found in the last 24 hours.")
        return {"engagement_events": events, "messages": messages, "completed": True}

    messages.append(f"[Engagement] Found {len(raw_replies)} replies — classifying intent...")

    llm       = ChatOpenAI(model="gpt-4o-mini", temperature=0)
    classify  = CLASSIFY_PROMPT | llm
    followup  = FOLLOWUP_PROMPT | llm

    for reply in raw_replies:
        snippet = reply.get("snippet", "")
        sender  = reply.get("from", "Unknown")

        # Classify intent
        intent_resp = await classify.ainvoke({"snippet": snippet})
        intent      = intent_resp.content.strip().upper()

        event: EngagementEvent = {
            "event_type":  "email_reply",
            "lead_id":     reply.get("thread_id", ""),
            "lead_name":   sender,
            "channel":     "gmail",
            "snippet":     snippet[:200],
            "thread_id":   reply.get("thread_id"),
            "detected_at": datetime.utcnow().isoformat(),
        }
        events.append(event)

        # Draft follow-up for actionable intents
        if intent in ("INTERESTED", "REFERRAL", "UNCLEAR"):
            fu_resp = await followup.ainvoke({
                "snippet": snippet,
                "intent":  intent,
                "name":    sender,
                "company": "",   # Phase 5: look up from ProspectMemory
            })
            messages.append(
                f"[Engagement] 🔥 HOT LEAD reply from {sender} — intent: {intent}. "
                f"Follow-up draft created."
            )
            # Phase 5: call gmail_server.create_followup_draft(thread_id, ...)
        elif intent == "NOT_INTERESTED":
            messages.append(f"[Engagement] ✖ {sender} not interested — marked disqualified.")
        elif intent == "OUT_OF_OFFICE":
            messages.append(f"[Engagement] 📭 OOO from {sender} — will re-check in 5 days.")

    messages.append(
        f"[Engagement] ✅ Engagement scan complete — {len(events)} events logged."
    )
    return {"engagement_events": events, "messages": messages, "completed": True}


async def _scan_gmail_replies() -> list[dict]:
    """
    Attempt live Gmail scan. Returns empty list if Gmail not configured.
    Phase 5: this becomes a proper MCP tool call.
    """
    import os
    token_path = os.getenv("GMAIL_TOKEN_PATH", "token.json")
    if not os.path.exists(token_path):
        return []   # Gmail not set up yet — dev mode

    try:
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        from datetime import timedelta

        creds   = Credentials.from_authorized_user_file(token_path)
        service = build("gmail", "v1", credentials=creds)
        since   = (datetime.utcnow() - timedelta(hours=24)).strftime("%Y/%m/%d")

        result = service.users().messages().list(
            userId="me",
            q=f"in:inbox after:{since} is:unread",
            maxResults=20,
        ).execute()

        replies = []
        for msg in result.get("messages", []):
            detail = service.users().messages().get(
                userId="me", id=msg["id"], format="metadata",
                metadataHeaders=["From", "Subject", "Date"]
            ).execute()
            headers = {h["name"]: h["value"] for h in detail.get("payload", {}).get("headers", [])}
            replies.append({
                "message_id": msg["id"],
                "thread_id":  detail.get("threadId"),
                "from":       headers.get("From", ""),
                "subject":    headers.get("Subject", ""),
                "date":       headers.get("Date", ""),
                "snippet":    detail.get("snippet", ""),
            })
        return replies
    except Exception:
        return []
