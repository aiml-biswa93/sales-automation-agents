"""
LinkedIn MCP Server — powered by Proxycurl API

Why Proxycurl?
  ✅ Legitimate, ToS-compliant LinkedIn data
  ✅ Used by enterprise sales tools (Apollo, Clay, etc.)
  ✅ ~$0.01 per profile lookup
  ✅ No risk of LinkedIn account ban

Tools exposed to agents:
  • search_people()       — find leads matching job title + company criteria
  • enrich_person()       — get full profile: email, phone, skills, experience
  • enrich_company()      — company size, funding, tech stack, headcount growth
  • search_companies()    — find companies matching ICP criteria
  • queue_linkedin_dm()   — add a DM to the human-approval queue (never auto-sends)

Get your Proxycurl key: https://nubela.co/proxycurl
Set: PROXYCURL_API_KEY in .env

Run standalone:
    python -m mcp_servers.linkedin_server
"""

import os
import uuid
import json
from datetime import datetime
from typing import Optional
import httpx
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel

mcp = FastMCP(
    "linkedin-server",
    instructions="LinkedIn lead research and DM queue via Proxycurl API",
)

PROXYCURL_BASE = "https://nubela.co/proxycurl/api"
_dm_queue: list[dict] = []   # In-memory DM queue (Phase 5: move to DB)


# ── Request models ────────────────────────────────────────────────────────────

class PeopleSearchParams(BaseModel):
    job_title: str
    company_name: Optional[str] = None
    company_domain: Optional[str] = None
    geo_urn: Optional[str] = None          # e.g. "103644278" for United States
    industry: Optional[str] = None
    limit: int = 10


class CompanySearchParams(BaseModel):
    name: Optional[str] = None
    domain: Optional[str] = None
    industry: Optional[str] = None
    employee_count_min: Optional[int] = None
    employee_count_max: Optional[int] = None


class LinkedInDM(BaseModel):
    lead_id: str
    linkedin_url: str
    recipient_name: str
    recipient_title: str
    recipient_company: str
    message_copy: str
    campaign_id: Optional[str] = None


# ── Dev mode stubs ────────────────────────────────────────────────────────────
# When PROXYCURL_API_KEY is not set, every tool returns rich realistic data.
# This lets you run the entire agent pipeline locally for free during development.

_STUB_PEOPLE = [
    {"linkedin_profile_url": "https://linkedin.com/in/sarah-chen-vpsales", "first_name": "Sarah",  "last_name": "Chen",    "headline": "VP Sales @ Acme SaaS",         "location": "San Francisco, CA", "company": "Acme SaaS"},
    {"linkedin_profile_url": "https://linkedin.com/in/mark-davis-revenue",  "first_name": "Mark",   "last_name": "Davis",   "headline": "Head of Revenue @ TechCorp",    "location": "New York, NY",      "company": "TechCorp"},
    {"linkedin_profile_url": "https://linkedin.com/in/priya-nair-cro",      "first_name": "Priya",  "last_name": "Nair",    "headline": "CRO @ GrowthOS",               "location": "Austin, TX",        "company": "GrowthOS"},
    {"linkedin_profile_url": "https://linkedin.com/in/james-park-sales",    "first_name": "James",  "last_name": "Park",    "headline": "VP Sales @ PipelineHQ",        "location": "Chicago, IL",       "company": "PipelineHQ"},
    {"linkedin_profile_url": "https://linkedin.com/in/emma-larsson-revenue", "first_name": "Emma",   "last_name": "Larsson", "headline": "Chief Revenue Officer @ NexGen","location": "Seattle, WA",       "company": "NexGen"},
    {"linkedin_profile_url": "https://linkedin.com/in/carlos-mendez-sales",  "first_name": "Carlos", "last_name": "Mendez",  "headline": "VP Sales @ Streamline.io",     "location": "Miami, FL",         "company": "Streamline.io"},
    {"linkedin_profile_url": "https://linkedin.com/in/aisha-okonkwo-growth", "first_name": "Aisha",  "last_name": "Okonkwo", "headline": "Head of Growth @ DataPilot",   "location": "Boston, MA",        "company": "DataPilot"},
    {"linkedin_profile_url": "https://linkedin.com/in/tom-walsh-revenue",    "first_name": "Tom",    "last_name": "Walsh",   "headline": "VP Revenue @ CloudBridge",     "location": "Denver, CO",        "company": "CloudBridge"},
]

_STUB_PROFILES = {
    "sarah-chen-vpsales":  {"first_name": "Sarah",  "last_name": "Chen",    "headline": "VP Sales @ Acme SaaS",          "summary": "10+ yrs building outbound sales engines at SaaS companies. Love pipeline, quota, and closing.", "personal_emails": ["sarah.chen@acmesaas.com"],   "experiences": [{"title": "VP Sales",          "company": "Acme SaaS",   "duration_short": "2 yrs"}], "skills": [{"name": "B2B Sales"}, {"name": "Outbound"}, {"name": "CRM"}, {"name": "SalesForce"}], "follower_count": 3200},
    "mark-davis-revenue":  {"first_name": "Mark",   "last_name": "Davis",   "headline": "Head of Revenue @ TechCorp",    "summary": "Revenue leader focused on PLG + sales-assist motions. Obsessed with pipeline efficiency.",      "personal_emails": ["mark.davis@techcorp.com"],   "experiences": [{"title": "Head of Revenue",   "company": "TechCorp",    "duration_short": "1 yr"}],  "skills": [{"name": "Revenue Operations"}, {"name": "Sales Leadership"}, {"name": "HubSpot"}],     "follower_count": 2100},
    "priya-nair-cro":      {"first_name": "Priya",  "last_name": "Nair",    "headline": "CRO @ GrowthOS",               "summary": "Building repeatable revenue. Former Salesforce AE. Joined GrowthOS at seed.",               "personal_emails": ["p.nair@growthos.io"],        "experiences": [{"title": "CRO",               "company": "GrowthOS",    "duration_short": "3 yrs"}], "skills": [{"name": "Sales Strategy"}, {"name": "GTM"}, {"name": "Pipeline"}],                      "follower_count": 4500},
    "james-park-sales":    {"first_name": "James",  "last_name": "Park",    "headline": "VP Sales @ PipelineHQ",        "summary": "Early-stage sales leader. Scaled PipelineHQ from $0 to $3M ARR.",                          "personal_emails": ["james@pipelinehq.com"],      "experiences": [{"title": "VP Sales",          "company": "PipelineHQ",  "duration_short": "2 yrs"}], "skills": [{"name": "Early-Stage Sales"}, {"name": "Outbound"}, {"name": "Sequencing"}],            "follower_count": 1800},
    "emma-larsson-revenue": {"first_name": "Emma",  "last_name": "Larsson", "headline": "Chief Revenue Officer @ NexGen","summary": "CRO building enterprise sales motion at NexGen. Ex-Gong, Salesloft.",                       "personal_emails": ["emma.larsson@nexgen.se"],    "experiences": [{"title": "CRO",               "company": "NexGen",      "duration_short": "18 mo"}], "skills": [{"name": "Enterprise Sales"}, {"name": "Gong"}, {"name": "Salesloft"}, {"name": "QBR"}],  "follower_count": 7200},
    "carlos-mendez-sales":  {"first_name": "Carlos","last_name": "Mendez",  "headline": "VP Sales @ Streamline.io",     "summary": "Multilingual sales leader. Scaled LATAM + US markets for Streamline.io.",                   "personal_emails": ["carlos@streamline.io"],      "experiences": [{"title": "VP Sales",          "company": "Streamline.io","duration_short": "1 yr"}], "skills": [{"name": "LATAM Sales"}, {"name": "Outbound"}, {"name": "HubSpot"}],                     "follower_count": 2900},
    "aisha-okonkwo-growth": {"first_name": "Aisha", "last_name": "Okonkwo", "headline": "Head of Growth @ DataPilot",  "summary": "Growth + demand gen. Background in PLG and content-led growth at DataPilot.",               "personal_emails": ["a.okonkwo@datapilot.ai"],    "experiences": [{"title": "Head of Growth",    "company": "DataPilot",   "duration_short": "2 yrs"}], "skills": [{"name": "PLG"}, {"name": "Demand Gen"}, {"name": "Analytics"}],                         "follower_count": 5100},
    "tom-walsh-revenue":    {"first_name": "Tom",   "last_name": "Walsh",   "headline": "VP Revenue @ CloudBridge",     "summary": "Revenue ops & sales. Led CloudBridge from Series A through B.",                             "personal_emails": ["t.walsh@cloudbridge.io"],    "experiences": [{"title": "VP Revenue",        "company": "CloudBridge", "duration_short": "3 yrs"}], "skills": [{"name": "Revenue Ops"}, {"name": "Sales Enablement"}, {"name": "Forecasting"}],          "follower_count": 3800},
}

def _is_dev_mode() -> bool:
    return not os.getenv("PROXYCURL_API_KEY", "").strip()

def _headers() -> dict:
    key = os.getenv("PROXYCURL_API_KEY", "")
    if not key:
        raise RuntimeError("PROXYCURL_API_KEY not set in environment.")
    return {"Authorization": f"Bearer {key}"}


async def _get(endpoint: str, params: dict) -> dict:
    """Make an authenticated GET to Proxycurl. Returns parsed JSON."""
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(
            f"{PROXYCURL_BASE}{endpoint}",
            headers=_headers(),
            params={k: v for k, v in params.items() if v is not None},
        )
        r.raise_for_status()
        return r.json()


# ── MCP Tools ─────────────────────────────────────────────────────────────────

@mcp.tool()
async def search_people(params: PeopleSearchParams) -> dict:
    """
    Search LinkedIn for people matching a job title and optional company/geo filters.
    Returns a list of LinkedIn profile URLs and basic metadata.

    Agents call this in the Researcher node to find leads matching the ICP.
    Cost: ~$0.03 per search call (returns up to 10 results).

    Dev mode (no PROXYCURL_API_KEY): returns 8 realistic stub profiles instantly.
    """
    if _is_dev_mode():
        results = _STUB_PEOPLE[:params.limit]
        return {
            "count": len(results),
            "dev_mode": True,
            "leads": [
                {
                    "linkedin_url": r["linkedin_profile_url"],
                    "first_name":   r["first_name"],
                    "last_name":    r["last_name"],
                    "headline":     r["headline"],
                    "location":     r["location"],
                    "company":      r["company"],
                }
                for r in results
            ],
            "next_page": None,
        }

    data = await _get("/v2/search/person", {
        "headline": params.job_title,
        "company": params.company_name,
        "geo_urn": params.geo_urn,
        "page_size": params.limit,
    })
    results = data.get("results", [])
    return {
        "count": len(results),
        "leads": [
            {
                "linkedin_url": r.get("linkedin_profile_url"),
                "first_name":   r.get("first_name"),
                "last_name":    r.get("last_name"),
                "headline":     r.get("headline"),
                "location":     r.get("location"),
                "company":      r.get("company"),
            }
            for r in results
        ],
        "next_page": data.get("next_page"),
    }


@mcp.tool()
async def enrich_person(linkedin_url: str, find_email: bool = True) -> dict:
    """
    Get the full LinkedIn profile for a person, including verified work email.

    Returns: name, title, company, skills, past experience, education,
             work_email (if find_email=True), phone_numbers.

    Agents call this in the Researcher node after search_people() to get
    the email address needed for Gmail outreach.
    Cost: ~$0.01 per enrichment + $0.01 extra for email lookup.

    Dev mode: returns realistic stub enrichment data matched by URL slug.
    """
    if _is_dev_mode():
        # Extract slug from URL: linkedin.com/in/sarah-chen-vpsales → sarah-chen-vpsales
        slug = linkedin_url.rstrip("/").split("/")[-1]
        data = _STUB_PROFILES.get(slug, _STUB_PROFILES["sarah-chen-vpsales"])
        return {
            "linkedin_url":   linkedin_url,
            "full_name":      f"{data['first_name']} {data['last_name']}",
            "first_name":     data["first_name"],
            "last_name":      data["last_name"],
            "headline":       data["headline"],
            "summary":        data["summary"],
            "location":       "United States",
            "company":        data["experiences"][0]["company"],
            "job_title":      data["experiences"][0]["title"],
            "work_email":     data["personal_emails"][0],
            "phone":          None,
            "skills":         [s["name"] for s in data["skills"]],
            "profile_pic":    None,
            "follower_count": data["follower_count"],
            "dev_mode":       True,
        }

    params = {
        "url": linkedin_url,
        "extra": "include",
        "inferred_salary": "include",
        "use_cache": "if-present",
    }
    if find_email:
        params["personal_email"] = "include"
        params["personal_contact_number"] = "include"

    data = await _get("/v2/linkedin", params)
    return {
        "linkedin_url":   linkedin_url,
        "full_name":      f"{data.get('first_name','')} {data.get('last_name','')}".strip(),
        "first_name":     data.get("first_name"),
        "last_name":      data.get("last_name"),
        "headline":       data.get("headline"),
        "summary":        data.get("summary"),
        "location":       data.get("location"),
        "company":        data.get("experiences", [{}])[0].get("company") if data.get("experiences") else None,
        "job_title":      data.get("experiences", [{}])[0].get("title") if data.get("experiences") else None,
        "work_email":     data.get("personal_emails", [None])[0],
        "phone":          data.get("personal_numbers", [None])[0],
        "skills":         [s.get("name") for s in data.get("skills", [])[:10]],
        "profile_pic":    data.get("profile_pic_url"),
        "follower_count": data.get("follower_count"),
    }


@mcp.tool()
async def enrich_company(company_url: str) -> dict:
    """
    Enrich a LinkedIn company page: size, industry, funding, tech stack, growth signals.

    Agents use this in the Scorer node to verify the company matches ICP size/industry
    and to add company-specific context to outreach emails.
    Cost: ~$0.03 per company lookup.
    """
    data = await _get("/linkedin/company", {"url": company_url})
    return {
        "name":              data.get("name"),
        "description":       data.get("description"),
        "industry":          data.get("industry"),
        "company_size":      data.get("company_size"),
        "employee_count":    data.get("extra", {}).get("ipo_date") or data.get("company_size_on_linkedin"),
        "founded_year":      data.get("founded_year"),
        "headquarters":      data.get("hq"),
        "specialities":      data.get("specialities", [])[:8],
        "funding_data":      data.get("funding_data"),
        "total_employees":   data.get("total_employees"),
        "linkedin_url":      company_url,
        "website":           data.get("website"),
        "tagline":           data.get("tagline"),
    }


@mcp.tool()
async def search_companies(params: CompanySearchParams) -> dict:
    """
    Search for companies matching ICP criteria (industry, employee count, name).
    Returns company LinkedIn URLs for follow-up enrichment.

    Used by Researcher agent to find target companies before finding people at them.
    Cost: ~$0.03 per search.
    """
    data = await _get("/linkedin/company/search", {
        "name":                 params.name,
        "industry":             params.industry,
        "employee_count_min":   params.employee_count_min,
        "employee_count_max":   params.employee_count_max,
    })
    return {
        "count":     len(data.get("results", [])),
        "companies": data.get("results", []),
    }


@mcp.tool()
async def queue_linkedin_dm(dm: LinkedInDM) -> dict:
    """
    Add a LinkedIn DM to the human-approval queue.

    ⚠️  This NEVER sends a message automatically.
    The DM copy is written by the Outreach agent, then a human reviews and
    approves it at GET /linkedin-queue before it's ready to send.

    This is intentional:
      • Keeps you compliant with LinkedIn's automation policies
      • Gives clients full control over what goes out in their name
      • The 'wow' moment for clients: AI drafts, you approve in one click

    Returns: queue_id for tracking, status='pending_approval'
    """
    item = {
        "queue_id":         str(uuid.uuid4()),
        "lead_id":          dm.lead_id,
        "linkedin_url":     dm.linkedin_url,
        "recipient_name":   dm.recipient_name,
        "recipient_title":  dm.recipient_title,
        "recipient_company":dm.recipient_company,
        "message_copy":     dm.message_copy,
        "campaign_id":      dm.campaign_id,
        "status":           "pending_approval",
        "created_at":       datetime.utcnow().isoformat(),
        "approved_at":      None,
        "sent_at":          None,
    }
    _dm_queue.append(item)
    return {
        "queue_id": item["queue_id"],
        "status":   "pending_approval",
        "message":  f"DM queued for {dm.recipient_name} @ {dm.recipient_company}. Awaiting human approval at GET /linkedin-queue.",
    }


@mcp.tool()
async def get_dm_queue(status: Optional[str] = None) -> dict:
    """
    Return the current DM queue. Optionally filter by status:
    'pending_approval' | 'approved' | 'sent' | 'rejected'
    """
    items = _dm_queue if not status else [d for d in _dm_queue if d["status"] == status]
    return {"count": len(items), "items": items}


@mcp.tool()
async def approve_dm(queue_id: str, edited_copy: Optional[str] = None) -> dict:
    """
    Approve a queued DM (optionally with edited copy).
    Sets status to 'approved' — ready for the human to paste into LinkedIn.
    """
    for item in _dm_queue:
        if item["queue_id"] == queue_id:
            item["status"] = "approved"
            item["approved_at"] = datetime.utcnow().isoformat()
            if edited_copy:
                item["message_copy"] = edited_copy
            return {"queue_id": queue_id, "status": "approved", "message_copy": item["message_copy"]}
    return {"error": f"Queue item {queue_id} not found."}


if __name__ == "__main__":
    mcp.run(transport="stdio")
