"""
API Tests — Phase 1

Covers:
  - Health / root
  - Campaign CRUD
  - Lead research (202 + background task)
  - Lead filters (status, min_score)
  - LinkedIn DM queue
  - SSE stream (event count + structure)
  - Pydantic validation rejection (bad payloads → 422)

Run: pytest tests/test_api.py -v
"""

import json
import pytest
from fastapi.testclient import TestClient
from api.main import app

client = TestClient(app)

# ── Shared valid ICP payload ──────────────────────────────────────────────────
VALID_ICP = {
    "industry": "SaaS",
    "company_size_min": 10,
    "company_size_max": 500,
    "job_titles": ["VP Sales", "Head of Revenue"],
    "geography": ["United States"],
}


# ── Health ────────────────────────────────────────────────────────────────────
def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "healthy"


def test_root():
    r = client.get("/")
    assert r.status_code == 200
    assert "sales-automation-agents" in r.json()["service"]


# ── Campaigns ────────────────────────────────────────────────────────────────
@pytest.fixture()
def campaign_id():
    """Create a campaign and return its id for use in other tests."""
    r = client.post("/campaigns", json={
        "name": "SaaS VP Sales Outreach",
        "icp": VALID_ICP,
        "max_leads": 50,
    })
    assert r.status_code == 201
    return r.json()["id"]


def test_create_campaign(campaign_id):
    # campaign_id fixture already asserts 201; just check the id is a non-empty string
    assert isinstance(campaign_id, str) and len(campaign_id) > 0


def test_list_campaigns(campaign_id):
    r = client.get("/campaigns")
    assert r.status_code == 200
    ids = [c["id"] for c in r.json()]
    assert campaign_id in ids


def test_get_campaign(campaign_id):
    r = client.get(f"/campaigns/{campaign_id}")
    assert r.status_code == 200
    assert r.json()["id"] == campaign_id


def test_get_campaign_404():
    r = client.get("/campaigns/nonexistent-id")
    assert r.status_code == 404


def test_delete_campaign(campaign_id):
    r = client.delete(f"/campaigns/{campaign_id}")
    assert r.status_code == 204
    # confirm it's gone
    r2 = client.get(f"/campaigns/{campaign_id}")
    assert r2.status_code == 404


# ── Lead research ────────────────────────────────────────────────────────────
@pytest.fixture()
def research_run():
    """Kick off a research run and return the parsed response."""
    r = client.post("/leads/research", json={
        "icp": VALID_ICP,
        "max_leads": 10,
    })
    assert r.status_code == 202
    return r.json()


def test_research_returns_202(research_run):
    assert research_run["status"] == "queued"
    assert "run_id" in research_run
    assert "/stream/runs/" in research_run["message"]


def test_run_status_endpoint(research_run):
    run_id = research_run["run_id"]
    r = client.get(f"/leads/runs/{run_id}")
    assert r.status_code == 200
    assert r.json()["id"] == run_id
    # TestClient runs BackgroundTasks synchronously, so status is complete here
    assert r.json()["status"] in ("queued", "running", "complete")


def test_run_status_404():
    r = client.get("/leads/runs/nonexistent-run")
    assert r.status_code == 404


# ── Lead listing + filters ────────────────────────────────────────────────────
def test_list_leads_returns_list():
    r = client.get("/leads")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_list_leads_after_run(research_run):
    """After a completed run, leads should appear in GET /leads."""
    r = client.get("/leads")
    assert r.status_code == 200
    leads = r.json()
    assert len(leads) > 0, "Expected leads after research run"


def test_list_leads_min_score_filter(research_run):
    r = client.get("/leads?min_score=85")
    assert r.status_code == 200
    for lead in r.json():
        assert lead["score"] is not None
        assert lead["score"] >= 85


def test_list_leads_status_filter(research_run):
    r = client.get("/leads?status=scored")
    assert r.status_code == 200
    for lead in r.json():
        assert lead["status"] == "scored"


def test_get_lead_by_id(research_run):
    leads = client.get("/leads").json()
    assert len(leads) > 0
    lead_id = leads[0]["id"]
    r = client.get(f"/leads/{lead_id}")
    assert r.status_code == 200
    assert r.json()["id"] == lead_id


def test_get_lead_404():
    r = client.get("/leads/nonexistent-lead")
    assert r.status_code == 404


# ── Pydantic validation (422 on bad input) ───────────────────────────────────
def test_research_rejects_missing_icp():
    """No icp field → 422 Unprocessable Entity."""
    r = client.post("/leads/research", json={"max_leads": 10})
    assert r.status_code == 422


def test_research_rejects_bad_score_range():
    """company_size_min > company_size_max → 422 (cross-field validator)."""
    r = client.post("/leads/research", json={
        "icp": {**VALID_ICP, "company_size_min": 1000, "company_size_max": 10},
        "max_leads": 10,
    })
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert any("company_size_min" in str(e) for e in detail)


def test_research_rejects_empty_job_titles():
    """job_titles must have at least 1 item."""
    r = client.post("/leads/research", json={
        "icp": {**VALID_ICP, "job_titles": []},
        "max_leads": 10,
    })
    assert r.status_code == 422


def test_research_rejects_max_leads_too_large():
    """max_leads le=500 enforced by Field constraint."""
    r = client.post("/leads/research", json={
        "icp": VALID_ICP,
        "max_leads": 9999,
    })
    assert r.status_code == 422


def test_campaign_rejects_missing_name():
    r = client.post("/campaigns", json={"icp": VALID_ICP})
    assert r.status_code == 422


# ── LinkedIn DM queue ────────────────────────────────────────────────────────
def test_linkedin_queue_list():
    r = client.get("/linkedin-queue")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_linkedin_queue_stats():
    r = client.get("/linkedin-queue/stats")
    assert r.status_code == 200
    stats = r.json()
    for key in ("total", "pending_approval", "approved", "rejected", "sent"):
        assert key in stats


# ── SSE stream ───────────────────────────────────────────────────────────────
def test_stream_demo_returns_events():
    """
    /stream/demo should emit SSE events with the correct structure.
    We read the raw response body and count `data:` lines.
    """
    with client.stream("GET", "/stream/demo") as r:
        assert r.status_code == 200
        assert "text/event-stream" in r.headers["content-type"]

        events = []
        for line in r.iter_lines():
            if line.startswith("data:"):
                payload = line[5:].strip()
                try:
                    events.append(json.loads(payload))
                except json.JSONDecodeError:
                    pass

    # should have researcher / scorer / outreach / engagement / orchestrator events
    assert len(events) >= 5

    agents_seen = {e.get("agent") for e in events if "agent" in e}
    for expected in ("researcher", "scorer", "outreach", "engagement"):
        assert expected in agents_seen, f"Missing agent: {expected}"


def test_stream_run_id_endpoint():
    """GET /stream/runs/{run_id} should also stream events."""
    with client.stream("GET", "/stream/runs/test-run-123") as r:
        assert r.status_code == 200
        assert "text/event-stream" in r.headers["content-type"]
