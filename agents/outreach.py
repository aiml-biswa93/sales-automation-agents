"""
Outreach Agent Node

For each qualified lead, this agent:
  1. Checks ProspectMemory → skip if already contacted
  2. Pulls relevant product snippets from KnowledgeBase (RAG)
  3. Writes a personalised cold email (subject + body)
  4. Writes a personalised LinkedIn DM (shorter, more casual)
  5. Sends email via Gmail MCP (as draft for first touch)
  6. Queues LinkedIn DM for human approval (never auto-sends)
  7. Records contact in ProspectMemory to prevent duplicates
"""

import uuid
import os
from datetime import datetime
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate

from agents.state import AgentState, DMQueueItem
from api.models.schemas import Lead, LeadStatus
from api.routes.linkedin_queue import add_to_queue
from memory.vector_store import ProspectMemory, KnowledgeBase


# ── Prompts ───────────────────────────────────────────────────────────────────

EMAIL_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """You are an expert B2B cold email copywriter. Write short, specific,
non-spammy outreach emails that get replies.

Rules:
- Max 5 sentences total (including subject)
- Subject: punchy, no clickbait, no caps-lock
- First sentence: something specific about THEIR company or recent news
- One clear value proposition tied to their pain
- CTA: soft ask — "Worth a 15-min call this week?"
- No buzzwords. No "I hope this finds you well."
- Sound like a real human, not a sales bot.

If product context is provided, weave in one specific proof point.

Return exactly:
SUBJECT: <subject line>
BODY:
<email body only, no salutation line>"""),
    ("human", """Lead:
Name: {name}
Title: {title}
Company: {company} ({size} employees, {industry})
LinkedIn: {linkedin_url}
Notes: {notes}

Product context: {product_context}

Our offer: We build AI agents that automate outbound sales — research,
scoring, and personalised outreach — so your team closes more without
hiring more reps.

Write the cold email."""),
])

DM_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """Write a short, warm LinkedIn connection request message.

Rules:
- Max 3 sentences (LinkedIn limit: 300 chars)
- Reference something specific about their work or company
- One light value hook — not a pitch, just curiosity
- End with a question or light ask
- Sound like a genuine peer, not a salesperson

Return only the message body — no subject, no greeting."""),
    ("human", """Lead: {name}, {title} at {company} ({industry})
Notes: {notes}
Our angle: AI sales automation that saves reps 5+ hours/week on prospecting.

Write the LinkedIn DM."""),
])


# ── Gmail send helper ─────────────────────────────────────────────────────────

async def _send_email_draft(lead: Lead, subject: str, body: str) -> str | None:
    """
    Send email as draft via Gmail API.
    Returns thread_id or None if Gmail isn't configured yet.
    Phase 5: replace with full MCP client call to gmail_server.
    """
    gmail_configured = bool(os.getenv("GMAIL_TOKEN_PATH") and
                            os.path.exists(os.getenv("GMAIL_TOKEN_PATH", "token.json")))
    if not gmail_configured:
        return None   # Dev mode — skip actual send

    try:
        # Direct Gmail API call (mirrors email_server.py logic)
        import base64
        from email.mime.text import MIMEText
        from email.mime.multipart import MIMEMultipart
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds = Credentials.from_authorized_user_file(
            os.getenv("GMAIL_TOKEN_PATH", "token.json")
        )
        service = build("gmail", "v1", credentials=creds)

        msg = MIMEMultipart("alternative")
        msg["To"]      = f"{lead.first_name} {lead.last_name} <{lead.email}>"
        msg["From"]    = os.getenv("GMAIL_SENDER_EMAIL", "me")
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))

        raw   = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
        draft = service.users().drafts().create(
            userId="me", body={"message": {"raw": raw}}
        ).execute()
        return draft.get("id")
    except Exception as e:
        return None


# ── Agent Node ────────────────────────────────────────────────────────────────

async def outreach_node(state: AgentState) -> dict:
    """
    LangGraph node: write and dispatch personalised outreach for each scored lead.

    Outputs:
      • outreach_leads   — leads with email copy attached
      • dm_queue         — LinkedIn DMs awaiting human approval
      • email_thread_ids — Gmail draft/thread IDs for reply tracking
      • messages         — SSE log events
    """
    leads    = state["scored_leads"]
    campaign = state.get("campaign_id")
    messages = [f"[Outreach] Writing personalised email + LinkedIn DM for {len(leads)} leads..."]

    if not leads:
        return {
            "outreach_leads": [], "dm_queue": [],
            "email_thread_ids": [],
            "messages": ["[Outreach] No scored leads — nothing to write."],
        }

    llm_email = ChatOpenAI(model="gpt-4o",      temperature=0.7)
    llm_dm    = ChatOpenAI(model="gpt-4o-mini", temperature=0.8)
    email_chain = EMAIL_PROMPT | llm_email
    dm_chain    = DM_PROMPT    | llm_dm

    memory   = ProspectMemory()
    kb       = KnowledgeBase()

    outreach_leads: list[Lead] = []
    dm_items:       list[DMQueueItem] = []
    thread_ids:     list[str] = []

    for lead in leads:
        # ── 1. Duplicate check ────────────────────────────────────────────────
        if lead.email and memory.has_been_contacted(lead.email):
            messages.append(f"[Outreach] ⏭ Skipping {lead.first_name} {lead.last_name} — already contacted.")
            continue

        # ── 2. RAG: pull product context ──────────────────────────────────────
        query   = f"{lead.job_title} {lead.company} {lead.industry} pain points"
        context = kb.search(query, n=2)
        product_ctx = " | ".join(context) if context else "AI sales automation — 5+ hrs/week saved on prospecting"

        # ── 3. Write email ────────────────────────────────────────────────────
        email_resp = await email_chain.ainvoke({
            "name":            f"{lead.first_name} {lead.last_name}",
            "title":           lead.job_title,
            "company":         lead.company,
            "size":            lead.company_size or "unknown",
            "industry":        lead.industry or "tech",
            "linkedin_url":    lead.linkedin_url or "",
            "notes":           lead.notes or "",
            "product_context": product_ctx,
        })

        # Parse SUBJECT / BODY from LLM response
        lines   = email_resp.content.strip().split("\n")
        subject = next((l.replace("SUBJECT:", "").strip() for l in lines if l.startswith("SUBJECT:")), "Quick question")
        body_start = next((i for i, l in enumerate(lines) if l.strip() == "BODY:"), None)
        body    = "\n".join(lines[body_start + 1:]).strip() if body_start is not None else email_resp.content

        lead.outreach_copy = f"SUBJECT: {subject}\n\n{body}"
        lead.status = LeadStatus.OUTREACH_SENT

        # ── 4. Send as Gmail draft ────────────────────────────────────────────
        if lead.email:
            draft_id = await _send_email_draft(lead, subject, body)
            if draft_id:
                thread_ids.append(draft_id)
                messages.append(f"[Outreach] 📧 Gmail draft created for {lead.first_name} @ {lead.company}")
            else:
                messages.append(f"[Outreach] 📧 Email copy ready for {lead.first_name} @ {lead.company} (Gmail not configured — copy saved)")
        else:
            messages.append(f"[Outreach] ⚠ No email for {lead.first_name} {lead.last_name} — LinkedIn DM only")

        # ── 5. Write LinkedIn DM ──────────────────────────────────────────────
        if lead.linkedin_url:
            dm_resp = await dm_chain.ainvoke({
                "name":     f"{lead.first_name} {lead.last_name}",
                "title":    lead.job_title,
                "company":  lead.company,
                "industry": lead.industry or "tech",
                "notes":    lead.notes or "",
            })
            dm_copy = dm_resp.content.strip()[:300]   # LinkedIn 300 char limit

            # ── 6. Queue DM for human approval ───────────────────────────────
            dm_item: DMQueueItem = {
                "queue_id":          str(uuid.uuid4()),
                "lead_id":           lead.id or str(uuid.uuid4()),
                "linkedin_url":      lead.linkedin_url,
                "recipient_name":    f"{lead.first_name} {lead.last_name}",
                "recipient_title":   lead.job_title,
                "recipient_company": lead.company,
                "message_copy":      dm_copy,
                "campaign_id":       campaign,
                "status":            "pending_approval",
                "created_at":        datetime.utcnow().isoformat(),
                "approved_at":       None,
                "sent_at":           None,
            }
            dm_items.append(dm_item)
            add_to_queue(dm_item)   # Push to FastAPI queue route
            messages.append(f"[Outreach] 💬 LinkedIn DM queued for {lead.first_name} @ {lead.company} — awaiting your approval")

        # ── 7. Record in prospect memory ──────────────────────────────────────
        if lead.email:
            memory.record_contact(
                lead_id=lead.id or "",
                email=lead.email,
                company=lead.company,
                outreach_copy=lead.outreach_copy or "",
            )

        outreach_leads.append(lead)

    messages.append(
        f"[Outreach] ✅ Done — {len(outreach_leads)} emails written, "
        f"{len(dm_items)} LinkedIn DMs queued for approval."
    )
    return {
        "outreach_leads":   outreach_leads,
        "dm_queue":         dm_items,
        "email_thread_ids": thread_ids,
        "messages":         messages,
    }
