"""
Researcher Agent Node

Uses the LinkedIn MCP server (or Proxycurl directly) to:
  1. Search for people matching the ICP (job title, industry, geo)
  2. Enrich each profile to get verified work email + company context
  3. Return fully populated Lead objects ready for scoring

Three execution modes (auto-selected by environment):
  Dev mode   (no PROXYCURL_API_KEY):
    Returns rich stub leads from STUB_LEADS list. Zero API cost.
    Full pipeline still runs — scoring, outreach, engagement all work.

  MCP mode   (PROXYCURL_API_KEY + USE_MCP_RESEARCHER=true):
    Calls linkedin_server tools via MCP ClientSession (stdio transport).
    This is the architecturally correct pattern for Phase 5+ production:
    agents never call external APIs directly — they go through MCP servers.
    Demonstrates: Host → Client → Server tool call flow end-to-end.

  Direct mode (PROXYCURL_API_KEY, USE_MCP_RESEARCHER not set):
    Calls Proxycurl REST API directly via httpx.
    Simpler for quick integration tests — skip MCP overhead.

Why MCP mode matters:
  Swapping the CRM, email provider, or LinkedIn scraper requires changing
  ONE MCP server — not touching the agent code. The agent always calls
  "search_people" regardless of what's behind it.
"""

import json
import os
import uuid
from typing import Optional
import httpx

from agents.state import AgentState
from api.models.schemas import Lead, LeadStatus


# ── Proxycurl direct client ───────────────────────────────────────────────────

PROXYCURL_BASE = "https://nubela.co/proxycurl/api"


async def _proxycurl_get(endpoint: str, params: dict) -> dict:
    """Direct Proxycurl API call — used in direct mode (no MCP overhead)."""
    api_key = os.getenv("PROXYCURL_API_KEY", "")
    if not api_key:
        return {}
    async with httpx.AsyncClient(timeout=30.0) as client:
        r = await client.get(
            f"{PROXYCURL_BASE}{endpoint}",
            headers={"Authorization": f"Bearer {api_key}"},
            params={k: v for k, v in params.items() if v is not None},
        )
        r.raise_for_status()
        return r.json()


# ── MCP tool call integration ─────────────────────────────────────────────────

async def _mcp_research_leads(icp, max_leads: int) -> list[Lead]:
    """
    Call the LinkedIn MCP server via ClientSession (stdio transport).

    This is the Phase 5 production pattern:
      agent → MCP Client → linkedin_server → Proxycurl API → LinkedIn data

    Why go through MCP instead of calling Proxycurl directly?
      - The agent is decoupled from the LinkedIn data source
      - Swap Proxycurl for Apollo.io or PhantomBuster by updating the MCP
        server — agent code doesn't change
      - MCP server handles rate limiting, retries, and caching centrally
      - Audit log: every tool call is traceable through the MCP host

    MCP call flow (stdio transport):
      1. Spawn linkedin_server as a subprocess
      2. Send JSON-RPC "tools/call" requests over stdin/stdout
      3. Parse JSON responses from the server
      4. Map results to Lead objects
      5. Subprocess terminates when context manager exits
    """
    from mcp import ClientSession
    from mcp.client.stdio import stdio_client, StdioServerParameters

    env = {
        "PYTHONPATH": ".",
        "PROXYCURL_API_KEY": os.getenv("PROXYCURL_API_KEY", ""),
    }

    server_params = StdioServerParameters(
        command="python3",
        args=["-m", "mcp_servers.linkedin_server"],
        env=env,
    )

    leads: list[Lead] = []

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # ── Step 1: Search for people matching ICP ────────────────────
            search_result = await session.call_tool("search_people", {
                "params": {
                    "job_title": icp.job_titles[0] if icp.job_titles else "VP Sales",
                    "industry":  icp.industry,
                    "limit":     max_leads,
                }
            })
            search_data = json.loads(search_result.content[0].text)

            # ── Step 2: Enrich each profile ───────────────────────────────
            for profile in search_data.get("leads", []):
                try:
                    enrich_result = await session.call_tool("enrich_person", {
                        "linkedin_url": profile["linkedin_url"],
                        "find_email":   True,
                    })
                    enriched = json.loads(enrich_result.content[0].text)
                    lead = _map_mcp_enriched_to_lead(profile, enriched, icp)
                    leads.append(lead)
                except Exception:
                    continue   # Skip profiles that fail enrichment

    return leads


def _map_mcp_enriched_to_lead(profile: dict, enriched: dict, icp) -> Lead:
    """Map MCP linkedin_server enrich_person output to a Lead object."""
    return Lead(
        id=str(uuid.uuid4()),
        first_name=enriched.get("first_name", profile.get("first_name", "")),
        last_name=enriched.get("last_name",  profile.get("last_name", "")),
        email=enriched.get("work_email") or enriched.get("personal_email"),
        linkedin_url=enriched.get("linkedin_url") or profile.get("linkedin_url"),
        company=enriched.get("company", profile.get("company", "")),
        job_title=enriched.get("job_title", icp.job_titles[0] if icp.job_titles else ""),
        company_size=enriched.get("company_size"),
        industry=enriched.get("industry") or icp.industry,
        status=LeadStatus.RESEARCHED,
        notes=f"MCP enrichment via linkedin_server | {enriched.get('location', '')}",
    )


# ── Stub data for dev mode ────────────────────────────────────────────────────

STUB_LEADS = [
    {
        "first_name": "Sarah", "last_name": "Chen",
        "headline": "VP of Sales @ Acme SaaS",
        "linkedin_profile_url": "https://www.linkedin.com/in/sarah-chen-vpsales",
        "company": "Acme SaaS", "location": "San Francisco, CA",
    },
    {
        "first_name": "Mark", "last_name": "Davis",
        "headline": "Head of Revenue @ TechCorp",
        "linkedin_profile_url": "https://www.linkedin.com/in/mark-davis-revenue",
        "company": "TechCorp", "location": "New York, NY",
    },
    {
        "first_name": "Priya", "last_name": "Nair",
        "headline": "Director of Growth @ ScaleUp Inc",
        "linkedin_profile_url": "https://www.linkedin.com/in/priya-nair-growth",
        "company": "ScaleUp Inc", "location": "Austin, TX",
    },
    {
        "first_name": "James", "last_name": "Okafor",
        "headline": "VP Business Development @ CloudFlow",
        "linkedin_profile_url": "https://www.linkedin.com/in/james-okafor-biz",
        "company": "CloudFlow", "location": "Chicago, IL",
    },
    {
        "first_name": "Emma", "last_name": "Larsson",
        "headline": "Chief Revenue Officer @ NexGen",
        "linkedin_profile_url": "https://www.linkedin.com/in/emma-larsson-cro",
        "company": "NexGen", "location": "Boston, MA",
    },
    {
        "first_name": "David", "last_name": "Kim",
        "headline": "VP Sales @ Revflow",
        "linkedin_profile_url": "https://www.linkedin.com/in/david-kim-vpsales",
        "company": "Revflow", "location": "Seattle, WA",
    },
    {
        "first_name": "Sofia", "last_name": "Reyes",
        "headline": "CRO @ GrowthBase",
        "linkedin_profile_url": "https://www.linkedin.com/in/sofia-reyes-cro",
        "company": "GrowthBase", "location": "Miami, FL",
    },
    {
        "first_name": "Liam", "last_name": "O'Brien",
        "headline": "Head of Revenue @ PipelinePro",
        "linkedin_profile_url": "https://www.linkedin.com/in/liam-obrien-revenue",
        "company": "PipelinePro", "location": "Chicago, IL",
    },
]


def _stub_enrich(profile: dict, icp) -> Lead:
    """Build a Lead from stub data — dev mode without any API key."""
    first = profile.get("first_name", "")
    last  = profile.get("last_name",  "")
    email = (
        f"{first.lower()}.{last.lower()}@"
        f"{profile.get('company', 'example').lower().replace(' ', '')}.com"
    )
    title = icp.job_titles[0] if icp.job_titles else profile.get("headline", "")
    return Lead(
        id=str(uuid.uuid4()),
        first_name=first,
        last_name=last,
        email=email,
        linkedin_url=profile.get("linkedin_profile_url"),
        company=profile.get("company", "Unknown"),
        job_title=title,
        company_size=None,
        industry=icp.industry,
        status=LeadStatus.RESEARCHED,
        notes=f"Location: {profile.get('location', '')}",
    )


def _enrich_to_lead(raw: dict, enriched: dict, icp) -> Lead:
    """Map Proxycurl enrichment response to Lead — direct mode."""
    experiences = enriched.get("experiences", [])
    current     = experiences[0] if experiences else {}
    emails      = enriched.get("personal_emails", [])
    return Lead(
        id=str(uuid.uuid4()),
        first_name=enriched.get("first_name", raw.get("first_name", "")),
        last_name=enriched.get("last_name",  raw.get("last_name", "")),
        email=emails[0] if emails else None,
        linkedin_url=raw.get("linkedin_profile_url"),
        company=current.get("company") or raw.get("company"),
        job_title=current.get("title") or enriched.get("headline"),
        company_size=enriched.get("company_size_on_linkedin"),
        industry=enriched.get("industry") or icp.industry,
        status=LeadStatus.RESEARCHED,
        notes=(enriched.get("summary", "") or "")[:300] or None,
    )


# ── Agent Node ────────────────────────────────────────────────────────────────

async def researcher_node(state: AgentState) -> dict:
    """
    LangGraph node: find and enrich LinkedIn leads matching the ICP.

    Mode selection (env vars):
      Dev mode:    no PROXYCURL_API_KEY                            → rich stubs
      MCP mode:    PROXYCURL_API_KEY + USE_MCP_RESEARCHER=true    → MCP ClientSession
      Direct mode: PROXYCURL_API_KEY, USE_MCP_RESEARCHER not set  → direct httpx

    Phase 5+ production recommendation: MCP mode.
    Swapping the data source (Proxycurl → Apollo) = updating the MCP server only.
    """
    icp       = state["icp"]
    max_leads = state.get("max_leads", 10)
    messages  = [
        f"[Researcher] Searching LinkedIn for {icp.industry} leaders — titles: {icp.job_titles}"
    ]

    proxycurl_key = os.getenv("PROXYCURL_API_KEY", "").strip()
    use_mcp       = os.getenv("USE_MCP_RESEARCHER", "").lower() == "true"

    if use_mcp:
        # ── MCP mode: go through linkedin_server MCP ──────────────────────
        # The MCP server handles its own dev/prod mode:
        #   - PROXYCURL_API_KEY set in server env → live Proxycurl calls
        #   - No key → rich stub data (dev mode inside the server)
        # Agent doesn't need to know — it just calls the tool.
        messages.append(
            "[Researcher] MCP mode — calling linkedin_server.search_people + enrich_person"
        )
        try:
            leads = await _mcp_research_leads(icp, max_leads)
            messages.append(
                f"[Researcher] MCP enrichment complete — {len(leads)} leads via linkedin_server"
            )
        except Exception as exc:
            messages.append(f"[Researcher] ⚠ MCP call failed ({exc}) — falling back to stubs")
            leads = [_stub_enrich(p, icp) for p in STUB_LEADS[:max_leads]]

    elif proxycurl_key:
        # ── Direct mode: call Proxycurl REST directly ─────────────────────
        messages.append("[Researcher] Direct mode — calling Proxycurl API via httpx...")
        try:
            search_results = await _proxycurl_search(icp, max_leads)
            messages.append(f"[Researcher] Found {len(search_results)} profiles. Enriching...")
            leads = []
            for profile in search_results[:max_leads]:
                url = profile.get("linkedin_profile_url")
                if not url:
                    continue
                try:
                    enriched = await _proxycurl_get("/v2/linkedin", {
                        "url": url, "extra": "include",
                        "personal_email": "include", "use_cache": "if-present",
                    })
                    leads.append(_enrich_to_lead(profile, enriched, icp))
                    messages.append(
                        f"[Researcher] ✓ {profile.get('first_name')} {profile.get('last_name')} "
                        f"@ {profile.get('company')}"
                    )
                except Exception as e:
                    messages.append(f"[Researcher] ⚠ Skipped {url}: {e}")
        except Exception as exc:
            messages.append(f"[Researcher] ⚠ Proxycurl failed ({exc}) — falling back to stubs")
            leads = [_stub_enrich(p, icp) for p in STUB_LEADS[:max_leads]]

    else:
        # ── Dev mode: stub data ───────────────────────────────────────────
        messages.append(
            "[Researcher] No PROXYCURL_API_KEY — using stub data (set key for live search)"
        )
        leads = [_stub_enrich(p, icp) for p in STUB_LEADS[:max_leads]]
        messages.append(f"[Researcher] Prepared {len(leads)} stub leads for dev testing.")

    messages.append(
        f"[Researcher] ✅ Research complete — {len(leads)} leads ready for scoring."
    )
    return {"raw_leads": leads, "messages": messages}


async def _proxycurl_search(icp, max_leads: int) -> list[dict]:
    """Search Proxycurl for people matching the ICP."""
    geo_urn = None
    if icp.geography:
        geo_str = " ".join(icp.geography).lower()
        if any(x in geo_str for x in ("united states", "us", "usa")):
            geo_urn = "103644278"

    data = await _proxycurl_get("/v2/search/person", {
        "headline":  icp.job_titles[0] if icp.job_titles else "",
        "geo_urn":   geo_urn,
        "page_size": min(max_leads, 10),
    })
    return data.get("results", [])
