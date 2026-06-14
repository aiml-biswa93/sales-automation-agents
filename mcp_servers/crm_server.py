"""
CRM MCP Server

Exposes CRM operations as MCP tools that LangGraph agents can call.
The agents don't know (or care) whether the CRM is HubSpot, Salesforce,
or a spreadsheet — they just call the tool by name.

Phase 2: Build & test this server standalone.
Phase 5: Agents bind these tools via LangChain tool integration.

Run standalone:
    python -m mcp_servers.crm_server
"""

import os
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel
from typing import Optional

mcp = FastMCP("crm-server", description="CRM integration tools for sales agents")


class ContactUpsert(BaseModel):
    email: str
    first_name: str
    last_name: str
    company: str
    job_title: str
    lead_score: Optional[float] = None
    notes: Optional[str] = None


@mcp.tool()
async def upsert_contact(contact: ContactUpsert) -> dict:
    """
    Create or update a contact in the CRM.
    Agents call this after outreach copy is ready to push leads into the pipeline.
    """
    # TODO: Replace with real HubSpot / Salesforce API call
    # import hubspot; client = hubspot.Client.create(access_token=os.getenv("HUBSPOT_API_KEY"))
    print(f"[CRM] Upserting contact: {contact.email}")
    return {
        "status": "success",
        "crm_id": f"stub_{contact.email.replace('@', '_')}",
        "message": f"Contact {contact.email} synced to CRM",
    }


@mcp.tool()
async def get_contact(email: str) -> dict:
    """Look up an existing contact in the CRM by email."""
    # TODO: Real lookup
    return {"found": False, "email": email}


@mcp.tool()
async def log_activity(crm_id: str, activity_type: str, notes: str) -> dict:
    """
    Log a sales activity (email sent, call made, etc.) against a CRM contact.
    Keeps the pipeline history accurate.
    """
    print(f"[CRM] Logging {activity_type} for {crm_id}")
    return {"status": "logged", "crm_id": crm_id, "activity": activity_type}


@mcp.tool()
async def get_pipeline_summary() -> dict:
    """Return a summary of the current sales pipeline for the dashboard."""
    return {
        "new_leads": 12,
        "contacted": 8,
        "qualified": 3,
        "closed_won": 1,
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
