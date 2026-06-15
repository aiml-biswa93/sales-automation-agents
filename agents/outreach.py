"""
Outreach Agent Node

For each qualified lead, this agent:
  1. Checks ProspectMemory → skip if already contacted
  2. Pulls product context from KnowledgeBase (RAG)
  3. Writes a personalised cold email (subject + body)
  4. Writes a personalised LinkedIn DM (max 300 chars)
  5. Saves email as Gmail draft (if token configured)
  6. Queues LinkedIn DM for human approval (NEVER auto-sends)
  7. Records contact in ProspectMemory

LLM selection (auto, via agents.llm):
  OpenAI  — if OPENAI_API_KEY set          → GPT-4o email + GPT-4o-mini DM
  Ollama  — if Ollama reachable locally     → local model (free, private)
  Dev     — no LLM available               → template copy (free)
"""

import os
import uuid
from datetime import datetime

from agents.state import AgentState, DMQueueItem
from agents.llm import get_creative_llm, get_llm_mode
from api.models.schemas import Lead, LeadStatus
from api.routes.linkedin_queue import add_to_queue


# ── Prompts ───────────────────────────────────────────────────────────────────

def _get_email_chain():
    from langchain_core.prompts import ChatPromptTemplate
    llm = get_creative_llm()
    if llm is None:
        return None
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
    return EMAIL_PROMPT | llm


def _get_dm_chain():
    from langchain_core.prompts import ChatPromptTemplate
    llm = get_creative_llm()
    if llm is None:
        return None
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
    return DM_PROMPT | llm


# ── Dev-mode template copy ────────────────────────────────────────────────────

def _template_email(lead: Lead) -> tuple[str, str]:
    """Rule-based email copy — no LLM needed."""
    subject = f"AI outbound for {lead.company}'s sales team"
    body = (
        f"Hi {lead.first_name},\n\n"
        f"Saw {lead.company} is growing fast — congrats on the momentum.\n\n"
        f"I build AI agents that automate outbound research and personalised "
        f"outreach for B2B sales teams. Most teams reclaim 5+ hours/week on "
        f"prospecting and see reply rates jump 2–3x.\n\n"
        f"Worth a 15-min call this week to see if it fits your team?\n\n"
        f"Best,\nBiswa"
    )
    return subject, body


def _template_dm(lead: Lead) -> str:
    """Rule-based LinkedIn DM copy — no LLM needed."""
    return (
        f"Hi {lead.first_name} — impressive work at {lead.company}. "
        f"I help {lead.job_title.split()[0]} leaders automate outbound with AI. "
        f"Worth a quick chat?"
    )[:300]


# ── Gmail send helper ─────────────────────────────────────────────────────────

async def _send_email_draft(lead: Lead, subject: str, body: str) -> str | None:
    """Create a Gmail draft. Returns draft_id or None if not configured."""
    token_path = os.getenv("GMAIL_TOKEN_PATH", "token.json")
    if not os.path.exists(token_path):
        return None  # Gmail not set up — dev mode

    try:
        import base64
        from email.mime.text import MIMEText
        from email.mime.multipart import MIMEMultipart
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build

        creds   = Credentials.from_authorized_user_file(token_path)
        service = build("gmail", "v1", credentials=creds)
        msg     = MIMEMultipart("alternative")
        msg["To"]      = f"{lead.first_name} {lead.last_name} <{lead.email}>"
        msg["From"]    = os.getenv("GMAIL_SENDER_EMAIL", "me")
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))
        raw   = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
        draft = service.users().drafts().create(
            userId="me", body={"message": {"raw": raw}}
        ).execute()
        return draft.get("id")
    except Exception:
        return None


# ── Agent Node ────────────────────────────────────────────────────────────────

async def outreach_node(state: AgentState) -> dict:
    """
    LangGraph node: write and dispatch personalised outreach for each scored lead.

    Dev mode  (no OPENAI_API_KEY): template copy, DM queued, ProspectMemory updated.
    Prod mode (key set):           GPT-4o email, GPT-4o-mini DM, RAG context from KB.

    Outputs:
      • outreach_leads   — leads with email copy attached
      • dm_queue         — LinkedIn DMs awaiting human approval
      • email_thread_ids — Gmail draft IDs for reply tracking
      • messages         — SSE log events
    """
    leads    = state["scored_leads"]
    campaign = state.get("campaign_id")
    messages = [f"[Outreach] Writing personalised outreach for {len(leads)} leads..."]

    if not leads:
        return {
            "outreach_leads":   [],
            "dm_queue":         [],
            "email_thread_ids": [],
            "messages":         ["[Outreach] No scored leads — nothing to write."],
        }

    llm_mode    = get_llm_mode()
    email_chain = _get_email_chain()
    dm_chain    = _get_dm_chain()
    use_llm     = email_chain is not None

    if use_llm:
        backend = "GPT-4o" if llm_mode == "openai" else f"Ollama ({os.getenv('OLLAMA_MODEL', 'llama3.1')})"
        messages.append(f"[Outreach] Using {backend} for personalised copy...")
    else:
        messages.append("[Outreach] No LLM available — using template copy (dev mode)")

    # ProspectMemory: skip already-contacted leads
    try:
        from memory.vector_store import ProspectMemory, KnowledgeBase
        memory = ProspectMemory()
        kb     = KnowledgeBase()
        use_memory = True
    except Exception:
        memory = None
        kb     = None
        use_memory = False

    outreach_leads: list[Lead] = []
    dm_items:       list[DMQueueItem] = []
    thread_ids:     list[str] = []

    for lead in leads:
        # ── 1. Duplicate check ──────────────────────────────────────────────
        if use_memory and lead.email and memory.has_been_contacted(lead.email):
            messages.append(
                f"[Outreach] ⏭ Skipping {lead.first_name} {lead.last_name} — already contacted."
            )
            continue

        # ── 2. Write copy ───────────────────────────────────────────────────
        if use_llm:
            product_ctx = "AI sales automation — 5+ hrs/week saved"
            if kb:
                ctx = kb.search(f"{lead.job_title} {lead.industry} pain points", n=2)
                if ctx:
                    product_ctx = " | ".join(ctx)

            email_resp = await email_chain.ainvoke({
                "name":            f"{lead.first_name} {lead.last_name}",
                "title":           lead.job_title,
                "company":         lead.company,
                "size":            str(lead.company_size or "unknown"),
                "industry":        lead.industry or "tech",
                "linkedin_url":    lead.linkedin_url or "",
                "notes":           lead.notes or "",
                "product_context": product_ctx,
            })
            lines     = email_resp.content.strip().split("\n")
            subject   = next((l.replace("SUBJECT:", "").strip() for l in lines if l.startswith("SUBJECT:")), "Quick question")
            body_idx  = next((i for i, l in enumerate(lines) if l.strip() == "BODY:"), None)
            body      = "\n".join(lines[body_idx + 1:]).strip() if body_idx is not None else email_resp.content

            dm_resp = await dm_chain.ainvoke({
                "name":     f"{lead.first_name} {lead.last_name}",
                "title":    lead.job_title,
                "company":  lead.company,
                "industry": lead.industry or "tech",
                "notes":    lead.notes or "",
            })
            dm_copy = dm_resp.content.strip()[:300]
        else:
            subject, body = _template_email(lead)
            dm_copy       = _template_dm(lead)

        lead.outreach_copy = f"SUBJECT: {subject}\n\n{body}"
        lead.status        = LeadStatus.OUTREACH_SENT

        # ── 3. Gmail draft ──────────────────────────────────────────────────
        if lead.email:
            draft_id = await _send_email_draft(lead, subject, body)
            if draft_id:
                thread_ids.append(draft_id)
                messages.append(
                    f"[Outreach] 📧 Gmail draft created — {lead.first_name} @ {lead.company} "
                    f"<{lead.email}>"
                )
            else:
                messages.append(
                    f"[Outreach] 📧 Email copy ready for {lead.first_name} @ {lead.company} "
                    f"(Gmail not configured — copy saved to lead)"
                )

        # ── 4. LinkedIn DM queue ────────────────────────────────────────────
        if lead.linkedin_url:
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
            try:
                add_to_queue(dm_item)  # Push to FastAPI linkedin-queue route
            except Exception:
                pass  # Outside FastAPI context in tests — OK

            messages.append(
                f"[Outreach] 💬 LinkedIn DM queued — {lead.first_name} @ {lead.company} "
                f"(awaiting your approval)"
            )

        # ── 5. Record in ProspectMemory ─────────────────────────────────────
        if use_memory and lead.email:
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
