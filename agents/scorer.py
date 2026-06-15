"""
Scorer Agent Node

Responsibilities:
  - Takes raw_leads from state
  - Scores each lead 0–100 against ICP criteria
  - Filters out leads below threshold (60)
  - Returns scored_leads sorted by score desc

LLM selection (auto, via agents.llm):
  OpenAI  — if OPENAI_API_KEY set          → GPT-4o-mini  (paid, best)
  Ollama  — if Ollama reachable locally     → local model  (free)
  Dev     — no LLM available               → rule-based   (free, deterministic)
"""

import json
import os
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import JsonOutputParser

from agents.state import AgentState
from agents.llm import get_llm, get_llm_mode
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

# ── Dev mode: deterministic rule-based scoring ────────────────────────────────

_TITLE_WEIGHTS = {
    "cro":               95,
    "chief revenue":     93,
    "vp sales":          92,
    "vp of sales":       92,
    "head of sales":     90,
    "head of revenue":   90,
    "director of sales": 82,
    "director of revenue": 80,
    "sales director":    80,
    "revenue":           75,
    "vp":                72,
    "head of growth":    70,
    "growth":            65,
    "business development": 60,
    "account executive": 55,
}


def _rule_based_score(lead: Lead, icp) -> float:
    """Score a lead without an LLM using keyword matching."""
    title_lower = (lead.job_title or "").lower()

    # Title score (up to 50 pts)
    title_score = 40  # default
    for keyword, pts in _TITLE_WEIGHTS.items():
        if keyword in title_lower:
            title_score = pts
            break

    # Industry match (up to 25 pts)
    industry_score = 0
    if lead.industry and icp.industry:
        if icp.industry.lower() in (lead.industry or "").lower():
            industry_score = 25
        elif any(kw.lower() in title_lower for kw in icp.keywords):
            industry_score = 15

    # Company size (up to 25 pts)
    size_score = 0
    if lead.company_size:
        if icp.company_size_min <= lead.company_size <= icp.company_size_max:
            size_score = 25
        elif lead.company_size < icp.company_size_min:
            size_score = 10
    else:
        size_score = 15  # unknown size — give benefit of the doubt

    return min(100.0, title_score * 0.5 + industry_score + size_score)


# ── Agent Node ────────────────────────────────────────────────────────────────

async def scorer_node(state: AgentState) -> dict:
    """
    LangGraph node: score leads against ICP.

    Dev mode  (no OPENAI_API_KEY): fast rule-based scoring, deterministic.
    Prod mode (key set):           GPT-4o-mini scoring with nuanced reasoning.
    """
    raw_leads = state["raw_leads"]
    icp       = state["icp"]
    messages  = [f"[Scorer] Scoring {len(raw_leads)} leads against ICP: {icp.industry}, titles={icp.job_titles}"]

    if not raw_leads:
        return {"scored_leads": [], "messages": ["[Scorer] No leads to score."]}

    llm_mode = get_llm_mode()
    llm      = get_llm(json_mode=True)   # JSON mode for structured score output

    if llm is not None:
        backend_label = "GPT-4o-mini" if llm_mode == "openai" else f"Ollama ({os.getenv('OLLAMA_MODEL', 'llama3.1')})"
        messages.append(f"[Scorer] Using {backend_label} for nuanced ICP scoring...")

        parser = JsonOutputParser()
        chain  = SCORER_PROMPT | llm | parser

        leads_summary = "\n".join(
            f"- ID:{l.id} | {l.first_name} {l.last_name} | {l.job_title} @ {l.company} "
            f"({l.company_size or '?'} employees, {l.industry or '?'})"
            for l in raw_leads
        )
        try:
            scores = await chain.ainvoke({
                "icp_summary":   f"{icp.industry}, {icp.company_size_min}–{icp.company_size_max} "
                                 f"employees, titles: {icp.job_titles}",
                "leads_summary": leads_summary,
            })
            # Ollama sometimes wraps output in a dict — handle both list and dict
            if isinstance(scores, dict):
                scores = scores.get("scores", list(scores.values())[0] if scores else [])
            score_map = {s["lead_id"]: float(s["score"]) for s in scores if "lead_id" in s}
            for lead in raw_leads:
                lead.score = score_map.get(lead.id, 50.0)
        except Exception as exc:
            messages.append(f"[Scorer] ⚠ LLM scoring failed ({exc}) — falling back to rule-based")
            for lead in raw_leads:
                lead.score = _rule_based_score(lead, icp)
    else:
        messages.append("[Scorer] No LLM available — using rule-based scoring (dev mode)")
        for lead in raw_leads:
            lead.score = _rule_based_score(lead, icp)

    # Apply status + filter
    scored = []
    for lead in raw_leads:
        lead.status = LeadStatus.SCORED
        if (lead.score or 0) >= 60:
            scored.append(lead)
            messages.append(
                f"[Scorer]   {lead.score:.0f}/100 ✅  {lead.first_name} {lead.last_name} "
                f"— {lead.job_title} @ {lead.company}"
            )
        else:
            messages.append(
                f"[Scorer]   {lead.score:.0f}/100 ✗   {lead.first_name} {lead.last_name} "
                f"— filtered out (below 60)"
            )

    scored.sort(key=lambda l: l.score or 0, reverse=True)
    messages.append(f"[Scorer] ✅ {len(scored)}/{len(raw_leads)} leads passed threshold.")
    return {"scored_leads": scored, "messages": messages}
