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

mcp = FastMCP("crm-server", instructions="CRM integration tools for sales agents")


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

    Phase 5: Replace stub with real HubSpot API call:
      import hubspot
      client = hubspot.Client.create(access_token=os.getenv('HUBSPOT_API_KEY'))
      client.crm.contacts.basic_api.create(...)
    """
    import sys
    crm_id = f"stub_{contact.email.replace('@', '_at_').replace('.', '_')}"
    print(f"[CRM] Upserting contact: {contact.email}", file=sys.stderr)  # stderr only — never stdout
    return {
        "status":  "created",
        "crm_id":  crm_id,
        "email":   contact.email,
        "message": f"Contact {contact.first_name} {contact.last_name} synced to CRM (stub)",
    }


@mcp.tool()
async def get_contact(email: str) -> dict:
    """
    Look up an existing contact in the CRM by email.
    Returns found=True with stub data if the email was previously upserted.
    """
    return {
        "found":     False,
        "email":     email,
        "message":   "Contact not found (stub — Phase 5 wires to HubSpot lookup)",
    }


@mcp.tool()
async def log_activity(crm_id: str, activity_type: str, notes: str) -> dict:
    """
    Log a sales activity (email_sent, call_made, dm_queued, reply_received) against a CRM contact.
    Keeps the pipeline history accurate for reporting.
    """
    import sys
    print(f"[CRM] {activity_type} logged for {crm_id}", file=sys.stderr)
    return {
        "status":        "logged",
        "crm_id":        crm_id,
        "activity_type": activity_type,
        "notes":         notes,
    }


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
