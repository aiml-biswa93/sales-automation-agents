"""
Scorer Agent Node

Responsibilities:
  - Takes raw_leads from state
  - Scores each lead 0–100 against ICP criteria
  - Filters out leads below threshold
  - Returns scored_leads sorted by score desc
"""

from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import JsonOutputParser

from agents.state import AgentState
from api.models.schemas import Lead, LeadStatus


SCORER_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """You are a sales qualification expert. Score leads 0–100 against the ICP.

Scoring criteria:
- Job title match (30 pts): Does the title match the target roles?
- Company fit (30 pts): Industry, size, and keywords match?
- Geography (20 pts): In the target region?
- Signal strength (20 pts): How confident are you in the data?

Return a JSON array: [{{"lead_id": "...", "score": 85, "reason": "..."}}]"""),
    ("human", """ICP: {icp_summary}

Leads to score:
{leads_summary}

Return JSON only."""),
])


async def scorer_node(state: AgentState) -> dict:
    """LangGraph node: score leads against ICP."""
    raw_leads = state["raw_leads"]
    icp = state["icp"]
    messages = [f"[Scorer] Scoring {len(raw_leads)} leads against ICP..."]

    if not raw_leads:
        return {"scored_leads": [], "messages": ["[Scorer] No leads to score."]}

    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0)
    parser = JsonOutputParser()
    chain = SCORER_PROMPT | llm | parser

    leads_summary = "\n".join(
        f"- ID:{l.id} | {l.first_name} {l.last_name} | {l.job_title} @ {l.company} "
        f"({l.company_size} employees, {l.industry})"
        for l in raw_leads
    )

    scores = await chain.ainvoke({
        "icp_summary": f"{icp.industry}, {icp.company_size_min}-{icp.company_size_max} employees, "
                       f"titles: {icp.job_titles}",
        "leads_summary": leads_summary,
    })

    # Apply scores back to lead objects
    score_map = {s["lead_id"]: s["score"] for s in scores}
    scored = []
    for lead in raw_leads:
        lead.score = score_map.get(lead.id, 50.0)
        lead.status = LeadStatus.SCORED
        scored.append(lead)

    scored.sort(key=lambda l: l.score or 0, reverse=True)
    qualified = [l for l in scored if (l.score or 0) >= 60]

    messages.append(f"[Scorer] {len(qualified)} leads scored above threshold (60/100).")
    return {"scored_leads": qualified, "messages": messages}
