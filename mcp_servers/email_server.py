"""
Gmail MCP Server — Real Gmail API Integration

Uses Google Gmail API with OAuth 2.0. Your Gmail account is already connected
in Claude's interface — this server handles the agent-side integration.

OAuth Setup (one time):
  1. Go to: https://console.cloud.google.com/
  2. Create project → Enable Gmail API
  3. Create OAuth 2.0 credentials (Desktop App)
  4. Download credentials.json to project root
  5. Run: python -m mcp_servers.email_server --setup
     This opens a browser, you log in, token.json is saved.

Set in .env:
  GMAIL_CREDENTIALS_PATH=credentials.json
  GMAIL_TOKEN_PATH=token.json
  GMAIL_SENDER_EMAIL=you@gmail.com

Tools exposed to agents:
  • send_email()           — send personalised outreach via Gmail
  • check_replies()        — detect replies to sent emails (engagement signal)
  • get_thread()           — read a full email thread
  • create_draft()         — create a draft for human review before sending
  • get_engagement_stats() — open/reply metrics per campaign

Run standalone:
    python -m mcp_servers.email_server
"""

import os
import base64
import json
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime, timedelta
from typing import Optional
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel

mcp = FastMCP("gmail-server", instructions="Gmail outreach and reply tracking for sales agents")

# Lazy-loaded Gmail API client
_gmail_service = None


def _get_gmail_service():
    """
    Authenticate and return a Gmail API service object.
    Uses saved token.json (created during --setup).
    """
    global _gmail_service
    if _gmail_service:
        return _gmail_service

    try:
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build

        SCOPES = [
            "https://www.googleapis.com/auth/gmail.send",
            "https://www.googleapis.com/auth/gmail.readonly",
            "https://www.googleapis.com/auth/gmail.compose",
        ]

        creds = None
        token_path = os.getenv("GMAIL_TOKEN_PATH", "token.json")
        creds_path = os.getenv("GMAIL_CREDENTIALS_PATH", "credentials.json")

        if os.path.exists(token_path):
            creds = Credentials.from_authorized_user_file(token_path, SCOPES)

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                raise RuntimeError(
                    "Gmail not authenticated. Run: python -m mcp_servers.email_server --setup"
                )

        _gmail_service = build("gmail", "v1", credentials=creds)
        return _gmail_service

    except ImportError:
        raise RuntimeError(
            "Google API client not installed. Run: pip install google-api-python-client google-auth-oauthlib"
        )


def _build_mime_message(to_email: str, to_name: str, subject: str, body: str,
                        from_name: str, reply_to: Optional[str] = None) -> str:
    """Build a MIME email and encode it as base64 for Gmail API."""
    msg = MIMEMultipart("alternative")
    msg["To"] = f"{to_name} <{to_email}>"
    msg["From"] = f"{from_name} <{os.getenv('GMAIL_SENDER_EMAIL', '')}>"
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to

    # Plain text part (always include for deliverability)
    msg.attach(MIMEText(body, "plain"))

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    return raw


# ── Request models ─────────────────────────────────────────────────────────────

class EmailPayload(BaseModel):
    to_email: str
    to_name: str
    subject: str
    body: str
    from_name: str = "Biswa"
    reply_to: Optional[str] = None
    lead_id: Optional[str] = None
    campaign_id: Optional[str] = None
    create_draft: bool = False    # True = save as draft, don't send


class ReplyCheckParams(BaseModel):
    campaign_id: Optional[str] = None
    since_hours: int = 24         # Check replies in last N hours
    max_results: int = 20


# ── MCP Tools ──────────────────────────────────────────────────────────────────

@mcp.tool()
async def send_email(payload: EmailPayload) -> dict:
    """
    Send a personalised outreach email via Gmail.

    If create_draft=True, saves as draft for human review instead of sending.
    Agents should set create_draft=True for the first message to a new prospect
    so a human can review before the first touch.

    Returns: message_id, thread_id for reply tracking.
    """
    service = _get_gmail_service()
    raw = _build_mime_message(
        payload.to_email, payload.to_name, payload.subject,
        payload.body, payload.from_name, payload.reply_to
    )

    if payload.create_draft:
        draft = service.users().drafts().create(
            userId="me",
            body={"message": {"raw": raw}}
        ).execute()
        return {
            "status": "draft_created",
            "draft_id": draft.get("id"),
            "to": payload.to_email,
            "subject": payload.subject,
            "message": "Draft saved. Review in Gmail before sending.",
        }

    message = service.users().messages().send(
        userId="me",
        body={"raw": raw}
    ).execute()

    return {
        "status": "sent",
        "message_id": message.get("id"),
        "thread_id": message.get("threadId"),
        "to": payload.to_email,
        "subject": payload.subject,
        "sent_at": datetime.utcnow().isoformat(),
    }


@mcp.tool()
async def check_replies(params: ReplyCheckParams) -> dict:
    """
    Scan Gmail inbox for replies to outreach emails.

    The Engagement agent calls this periodically to detect warm leads who replied.
    Replies trigger a follow-up workflow (human notification + suggested next step).

    Returns: list of reply threads with sender, snippet, and timestamp.
    """
    service = _get_gmail_service()
    since = (datetime.utcnow() - timedelta(hours=params.since_hours)).strftime("%Y/%m/%d")

    # Search for replies to sent mail (in-reply-to our threads)
    query = f"in:inbox after:{since} is:unread"
    if params.campaign_id:
        query += f" label:campaign-{params.campaign_id}"

    result = service.users().messages().list(
        userId="me",
        q=query,
        maxResults=params.max_results,
    ).execute()

    messages = result.get("messages", [])
    replies = []
    for msg in messages[:params.max_results]:
        detail = service.users().messages().get(
            userId="me", id=msg["id"], format="metadata",
            metadataHeaders=["From", "Subject", "Date"]
        ).execute()
        headers = {h["name"]: h["value"] for h in detail.get("payload", {}).get("headers", [])}
        replies.append({
            "message_id": msg["id"],
            "thread_id":  detail.get("threadId"),
            "from":       headers.get("From"),
            "subject":    headers.get("Subject"),
            "date":       headers.get("Date"),
            "snippet":    detail.get("snippet"),
        })

    return {
        "count":   len(replies),
        "replies": replies,
        "checked_since": f"last {params.since_hours} hours",
    }


@mcp.tool()
async def get_thread(thread_id: str) -> dict:
    """
    Read the full email thread for a prospect conversation.
    Engagement agent uses this to understand context before suggesting a follow-up.
    """
    service = _get_gmail_service()
    thread = service.users().threads().get(
        userId="me", id=thread_id, format="full"
    ).execute()

    messages = []
    for msg in thread.get("messages", []):
        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        body = ""
        payload = msg.get("payload", {})
        if payload.get("body", {}).get("data"):
            body = base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", errors="replace")
        messages.append({
            "id":      msg["id"],
            "from":    headers.get("From"),
            "date":    headers.get("Date"),
            "subject": headers.get("Subject"),
            "body":    body[:500],   # Truncate for agent context window
        })

    return {"thread_id": thread_id, "message_count": len(messages), "messages": messages}


@mcp.tool()
async def get_engagement_stats(label_name: Optional[str] = None) -> dict:
    """
    Return high-level engagement metrics from Gmail.
    Useful for the live dashboard and campaign reporting.
    """
    service = _get_gmail_service()
    sent = service.users().messages().list(
        userId="me", q="in:sent", maxResults=1
    ).execute()
    total_sent = sent.get("resultSizeEstimate", 0)

    unread = service.users().messages().list(
        userId="me", q="in:inbox is:unread", maxResults=1
    ).execute()
    total_replies = unread.get("resultSizeEstimate", 0)

    return {
        "emails_sent_approx": total_sent,
        "unread_replies":     total_replies,
        "reply_rate_approx":  f"{round((total_replies / max(total_sent, 1)) * 100, 1)}%",
        "note": "Approximate counts from Gmail API. For precise campaign metrics, use UTM tracking.",
    }


@mcp.tool()
async def create_followup_draft(
    thread_id: str,
    prospect_name: str,
    followup_body: str,
) -> dict:
    """
    Create a follow-up draft reply inside an existing thread.

    The Engagement agent calls this when a reply is detected — it drafts
    a contextual follow-up for the human to review and send.
    """
    service = _get_gmail_service()

    # Get original thread to extract headers for reply
    thread = service.users().threads().get(
        userId="me", id=thread_id, format="metadata",
        metadataHeaders=["Subject", "From", "Message-ID"]
    ).execute()

    first_msg = thread["messages"][0]
    headers  = {h["name"]: h["value"] for h in first_msg.get("payload", {}).get("headers", [])}
    subject  = headers.get("Subject", "")
    if not subject.startswith("Re:"):
        subject = f"Re: {subject}"

    msg = MIMEText(followup_body, "plain")
    msg["Subject"]    = subject
    msg["In-Reply-To"] = headers.get("Message-ID", "")
    msg["References"]  = headers.get("Message-ID", "")

    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode("utf-8")
    draft = service.users().drafts().create(
        userId="me",
        body={"message": {"raw": raw, "threadId": thread_id}}
    ).execute()

    return {
        "status":   "draft_created",
        "draft_id": draft.get("id"),
        "thread_id": thread_id,
        "subject":  subject,
        "message":  f"Follow-up draft for {prospect_name} ready in Gmail. Review and send.",
    }


# ── OAuth Setup (run once) ─────────────────────────────────────────────────────

def _run_oauth_setup():
    """Interactive OAuth flow — run once to generate token.json."""
    from google_auth_oauthlib.flow import InstalledAppFlow
    SCOPES = [
        "https://www.googleapis.com/auth/gmail.send",
        "https://www.googleapis.com/auth/gmail.readonly",
        "https://www.googleapis.com/auth/gmail.compose",
    ]
    creds_path = os.getenv("GMAIL_CREDENTIALS_PATH", "credentials.json")
    token_path = os.getenv("GMAIL_TOKEN_PATH", "token.json")
    flow = InstalledAppFlow.from_client_secrets_file(creds_path, SCOPES)
    creds = flow.run_local_server(port=0)
    with open(token_path, "w") as f:
        f.write(creds.to_json())
    print(f"✅ Gmail authenticated. Token saved to {token_path}")


if __name__ == "__main__":
    import sys
    if "--setup" in sys.argv:
        _run_oauth_setup()
    else:
        mcp.run(transport="stdio")
