"""
Email MCP Server

Exposes email operations as MCP tools. Agents call send_email()
after outreach copy is ready — they never touch SMTP directly.

Phase 2: Build & test standalone.
Phase 5: Outreach agent binds this tool and calls it at end of workflow.

Run standalone:
    python -m mcp_servers.email_server
"""

import os
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel, EmailStr

mcp = FastMCP("email-server", description="Email sending and tracking tools")


class EmailPayload(BaseModel):
    to_email: str
    to_name: str
    subject: str
    body: str
    from_name: str = "Biswa"
    reply_to: Optional[str] = None


from typing import Optional


@mcp.tool()
async def send_email(payload: EmailPayload) -> dict:
    """
    Send an outreach email via SMTP / Gmail API.
    Called by the Outreach agent after copy is written and approved.
    """
    # TODO: Real SMTP / Gmail API integration
    # import smtplib; server = smtplib.SMTP(os.getenv("SMTP_HOST"), 587)
    print(f"[Email] Sending to {payload.to_email}: {payload.subject}")
    return {
        "status": "sent",
        "to": payload.to_email,
        "subject": payload.subject,
        "message_id": f"stub_msg_{payload.to_email.split('@')[0]}",
    }


@mcp.tool()
async def check_reply(message_id: str) -> dict:
    """
    Check if a prospect has replied to a sent email.
    The engagement agent polls this to detect warm leads.
    """
    # TODO: Real Gmail API thread polling
    return {"message_id": message_id, "replied": False, "reply_body": None}


@mcp.tool()
async def get_email_stats(campaign_id: str) -> dict:
    """Return open/click/reply rates for a campaign."""
    return {
        "campaign_id": campaign_id,
        "sent": 50,
        "opened": 22,
        "clicked": 8,
        "replied": 4,
        "open_rate": "44%",
        "reply_rate": "8%",
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
