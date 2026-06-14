"""
Researcher Agent Node

Responsibilities:
  - Takes the ICP from state
  - Searches for matching leads (LinkedIn, web scraping, Apollo, etc.)
  - Returns raw (unscored) lead data

Phase 3: Wired into LangGraph graph as a node.
Phase 5: Uses MCP CRM server tools via LangChain tool binding.
"""

import uuid
from langchain_openai import ChatOpenAI
from langchain_core.prompts import ChatPromptTemplate

from agents.state import AgentState
from api.models.schemas import Lead, LeadStatus


RESEARCHER_PROMPT = ChatPromptTemplate.from_messages([
    ("system", """You are an expert B2B sales researcher. Given an Ideal Customer Profile (ICP),
identify and return structured data for potential leads that match the criteria.

For each lead provide:
- First & last name
- Job title
- Company name
- Company size estimate
- Industry
- LinkedIn URL (if findable)
- Why they match the ICP

Return your findings as a structured list. Be specific and realistic."""),
    ("human", """ICP Profile:
- Industry: {industry}
- Company size: {company_size_min}–{company_size_max} employees
- Target job titles: {job_titles}
- Geography: {geography}
- Keywords: {keywords}

Find up to {max_leads} high-quality leads. Return structured data only."""),
])


async def researcher_node(state: AgentState) -> dict:
    """
    LangGraph node: research leads based on ICP.

    In production this calls real data sources (Apollo API, LinkedIn Sales Nav, etc.)
    via MCP tools. For Phase 3 we use LLM-generated realistic stubs.
    """
    icp = state["icp"]
    messages = [f"[Researcher] Starting lead search for ICP: {icp.industry} / {icp.job_titles}"]

    # TODO Phase 5: replace with MCP tool calls to real lead databases
    # tools = [apollo_search_tool, linkedin_tool]
    # llm_with_tools = llm.bind_tools(tools)

    llm = ChatOpenAI(model="gpt-4o-mini", temperature=0.3)
    chain = RESEARCHER_PROMPT | llm

    response = await chain.ainvoke({
        "industry": icp.industry,
        "company_size_min": icp.company_size_min,
        "company_size_max": icp.company_size_max,
        "job_titles": ", ".join(icp.job_titles),
        "geography": icp.geography or "Worldwide",
        "keywords": ", ".join(icp.keywords or []),
        "max_leads": state["max_leads"],
    })

    # Parse LLM response into Lead objects
    # (Phase 5: structured output with Pydantic parser)
    raw_leads = _parse_leads_from_response(response.content)
    messages.append(f"[Researcher] Found {len(raw_leads)} potential leads.")

    return {
        "raw_leads": raw_leads,
        "messages": messages,
    }


def _parse_leads_from_response(content: str) -> list[Lead]:
    """
    Stub parser — Phase 5 replaces with structured LLM output (Pydantic).
    For now returns 3 realistic demo leads.
    """
    return [
        Lead(
            id=str(uuid.uuid4()),
            first_name="Sarah", last_name="Chen",
            job_title="VP of Sales", company="Acme SaaS",
            company_size=85, industry="SaaS",
            linkedin_url="https://linkedin.com/in/sarah-chen-vpsales",
            status=LeadStatus.RESEARCHED,
        ),
        Lead(
            id=str(uuid.uuid4()),
            first_name="Mark", last_name="Davis",
            job_title="Head of Revenue", company="TechCorp",
            company_size=200, industry="SaaS",
            linkedin_url="https://linkedin.com/in/mark-davis-revenue",
            status=LeadStatus.RESEARCHED,
        ),
        Lead(
            id=str(uuid.uuid4()),
            first_name="Priya", last_name="Nair",
            job_title="Director of Growth", company="ScaleUp Inc",
            company_size=45, industry="SaaS",
            linkedin_url="https://linkedin.com/in/priya-nair-growth",
            status=LeadStatus.RESEARCHED,
        ),
    ]
