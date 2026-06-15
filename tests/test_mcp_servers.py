"""
Phase 2 Tests — MCP Server Integration

Tests the MCP Host → Client → Server flow for all three servers.
All tests run in dev mode (no API keys needed).

Run: pytest tests/test_mcp_servers.py -v
"""

import asyncio
import json
import pytest
from mcp import ClientSession
from mcp.client.stdio import stdio_client, StdioServerParameters


# ── Helper: create a client session to a given MCP server ─────────────────────
def server_params(module: str) -> StdioServerParameters:
    return StdioServerParameters(
        command="python3",
        args=["-m", module],
        env={"PYTHONPATH": "."},
    )


async def _call(module: str, tool: str, args: dict) -> dict:
    """Open a client session, call one tool, return parsed JSON result."""
    async with stdio_client(server_params(module)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            result = await session.call_tool(tool, args)
            return json.loads(result.content[0].text)


async def _list_tools(module: str) -> list[str]:
    async with stdio_client(server_params(module)) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            tools = await session.list_tools()
            return [t.name for t in tools.tools]


# ══════════════════════════════════════════════════════════════════════════════
# LinkedIn Server Tests
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_linkedin_server_tool_list():
    tools = await _list_tools("mcp_servers.linkedin_server")
    assert "search_people"    in tools
    assert "enrich_person"    in tools
    assert "queue_linkedin_dm" in tools
    assert "approve_dm"       in tools
    assert "get_dm_queue"     in tools


@pytest.mark.asyncio
async def test_search_people_dev_mode():
    result = await _call("mcp_servers.linkedin_server", "search_people", {
        "params": {"job_title": "VP Sales", "industry": "SaaS", "limit": 5}
    })
    assert result["count"] == 5
    assert result.get("dev_mode") is True
    leads = result["leads"]
    assert len(leads) == 5
    # Every lead has the required fields
    for lead in leads:
        assert "linkedin_url" in lead
        assert "first_name"   in lead
        assert "company"      in lead


@pytest.mark.asyncio
async def test_enrich_person_dev_mode():
    result = await _call("mcp_servers.linkedin_server", "enrich_person", {
        "linkedin_url": "https://linkedin.com/in/sarah-chen-vpsales",
        "find_email": True,
    })
    assert result["first_name"]  == "Sarah"
    assert result["last_name"]   == "Chen"
    assert result["work_email"]  == "sarah.chen@acmesaas.com"
    assert result["company"]     == "Acme SaaS"
    assert result["dev_mode"]    is True
    assert len(result["skills"]) > 0


@pytest.mark.asyncio
async def test_enrich_person_unknown_slug_returns_default():
    """Unknown slug falls back to the first stub profile."""
    result = await _call("mcp_servers.linkedin_server", "enrich_person", {
        "linkedin_url": "https://linkedin.com/in/somebody-completely-unknown",
    })
    assert result["first_name"] == "Sarah"  # default stub


@pytest.mark.asyncio
async def test_queue_linkedin_dm():
    result = await _call("mcp_servers.linkedin_server", "queue_linkedin_dm", {
        "dm": {
            "lead_id":           "test-lead-001",
            "linkedin_url":      "https://linkedin.com/in/emma-larsson-revenue",
            "recipient_name":    "Emma Larsson",
            "recipient_title":   "CRO",
            "recipient_company": "NexGen",
            "message_copy":      "Hi Emma — would love to share how AI outbound cut quota time for CROs like you.",
            "campaign_id":       "test-camp",
        }
    })
    assert result["status"]   == "pending_approval"
    assert "queue_id" in result
    assert "NexGen"   in result["message"]


@pytest.mark.asyncio
async def test_approve_dm_and_get_queue_in_single_session():
    """
    IMPORTANT: Each _call() spawns a NEW server process with fresh in-memory state.
    Tests that depend on state from a previous call MUST share one session.
    This is the right pattern for stateful MCP tool sequences.
    """
    async with stdio_client(server_params("mcp_servers.linkedin_server")) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            # Queue a DM
            r1 = await session.call_tool("queue_linkedin_dm", {"dm": {
                "lead_id": "lead-002", "linkedin_url": "https://linkedin.com/in/test",
                "recipient_name": "Test User", "recipient_title": "VP", "recipient_company": "Acme",
                "message_copy": "Original copy",
            }})
            queued = json.loads(r1.content[0].text)
            queue_id = queued["queue_id"]
            assert queued["status"] == "pending_approval"

            # Verify it's in the queue (same server process)
            r2 = await session.call_tool("get_dm_queue", {})
            queue = json.loads(r2.content[0].text)
            assert queue["count"] >= 1
            assert any(item["queue_id"] == queue_id for item in queue["items"])

            # Approve with edited copy
            r3 = await session.call_tool("approve_dm", {
                "queue_id":    queue_id,
                "edited_copy": "Edited and approved copy",
            })
            approved = json.loads(r3.content[0].text)
            assert approved["status"]       == "approved"
            assert approved["message_copy"] == "Edited and approved copy"

            # Queue should now show approved status
            r4 = await session.call_tool("get_dm_queue", {"status": "approved"})
            approved_queue = json.loads(r4.content[0].text)
            assert approved_queue["count"] >= 1


# ══════════════════════════════════════════════════════════════════════════════
# CRM Server Tests
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_crm_server_tool_list():
    tools = await _list_tools("mcp_servers.crm_server")
    assert "upsert_contact"      in tools
    assert "get_contact"         in tools
    assert "log_activity"        in tools
    assert "get_pipeline_summary" in tools


@pytest.mark.asyncio
async def test_crm_upsert_and_get_contact():
    upserted = await _call("mcp_servers.crm_server", "upsert_contact", {
        "contact": {
            "email":      "sarah.chen@acmesaas.com",
            "first_name": "Sarah",
            "last_name":  "Chen",
            "company":    "Acme SaaS",
            "job_title":  "VP Sales",
            "lead_score": 91.0,
        }
    })
    assert upserted["status"] == "created"
    assert "crm_id" in upserted

    fetched = await _call("mcp_servers.crm_server", "get_contact", {
        "email": "sarah.chen@acmesaas.com"
    })
    assert isinstance(fetched, dict)
    assert "email" in fetched


@pytest.mark.asyncio
async def test_crm_log_activity():
    result = await _call("mcp_servers.crm_server", "log_activity", {
        "crm_id":        "stub_sarah_chen_at_acmesaas_com",
        "activity_type": "email_sent",
        "notes":         "Sent personalised cold email — Automate your outbound",
    })
    assert result["status"]        == "logged"
    assert result["activity_type"] == "email_sent"


@pytest.mark.asyncio
async def test_crm_pipeline_summary():
    result = await _call("mcp_servers.crm_server", "get_pipeline_summary", {})
    assert isinstance(result, dict)
