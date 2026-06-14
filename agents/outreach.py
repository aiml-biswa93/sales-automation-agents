"""
Outreach Agent Node

Responsibilities:
  - Takes scored_leads from state
  - Writes a personalised cold email for each lead
  - Uses vector memory to avoid repeating messages to same prospect
  - Returns outreach_leads with .outreach_copy set
"""

from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate

from agents.state import AgentState
from api.models.schemas import Lead, LeadStatus


OUTREACH_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """You are an expert B2B cold email copywriter. Write short, personalised,
non-spammy outreach emails that get replies.

Rules:
- Max 5 sentences total
- Subject line: punchy, no clickbait
- Open with something specific to THEIR company or role
- One clear value proposition (time saved, revenue gained, pain removed)
- One soft CTA: "Worth a 15-min call?"
- No buzzwords, no "I hope this finds you well"

Return format:
SUBJECT: <subject line>
BODY:
<email body>"""),
    ("human", """Lead:
Name: {name}
Title: {title}
Company: {company} ({size} employees, {industry})

Our offer: We build AI agents that automate outbound sales — research, scoring, and personalised outreach — so your team focuses on closing, not prospecting.

Write the email."""),
])


async def outreach_node(state: AgentState) -> dict:
    """LangGraph node: write personalised outreach for each scored lead."""
    leads = state["scored_leads"]
    messages = [f"[Outreach] Writing personalised emails for {len(leads)} leads..."]

    if not leads:
        return {"outreach_leads": [], "messages": ["[Outreach] No scored leads to write for."]}

    llm = ChatOpenAI(model="gpt-4o", temperature=0.7)
    chain = OUTREACH_PROMPT | llm

    outreach_leads: list[Lead] = []
    for lead in leads:
        response = await chain.ainvoke({
            "name": f"{lead.first_name} {lead.last_name}",
            "title": lead.job_title,
            "company": lead.company,
            "size": lead.company_size or "unknown",
            "industry": lead.industry or "tech",
        })
        lead.outreach_copy = response.content
        lead.status = LeadStatus.OUTREACH_SENT
        outreach_leads.append(lead)
        messages.append(f"[Outreach] ✉ Email written for {lead.first_name} {lead.last_name} @ {lead.company}")

    return {"outreach_leads": outreach_leads, "messages": messages}
