"""
API Tests — Phase 1

Run: pytest tests/test_api.py -v
"""

import pytest
from fastapi.testclient import TestClient
from api.main import app

client = TestClient(app)


def test_health():
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "healthy"


def test_root():
    r = client.get("/")
    assert r.status_code == 200
    assert "sales-automation-agents" in r.json()["service"]


def test_create_campaign():
    payload = {
        "name": "SaaS VP Sales Outreach",
        "icp": {
            "industry": "SaaS",
            "company_size_min": 10,
            "company_size_max": 500,
            "job_titles": ["VP Sales", "Head of Revenue"],
            "geography": "United States",
        },
        "max_leads": 50,
    }
    r = client.post("/campaigns", json=payload)
    assert r.status_code == 201
    data = r.json()
    assert data["name"] == "SaaS VP Sales Outreach"
    assert data["status"] == "active"
    return data["id"]


def test_list_campaigns():
    r = client.get("/campaigns")
    assert r.status_code == 200
    assert isinstance(r.json(), list)


def test_start_lead_research():
    payload = {
        "icp": {
            "industry": "SaaS",
            "company_size_min": 10,
            "company_size_max": 200,
            "job_titles": ["VP Sales"],
        },
        "max_leads": 10,
    }
    r = client.post("/leads/research", json=payload)
    assert r.status_code == 202
    data = r.json()
    assert "run_id" in data
    assert data["status"] == "queued"


def test_list_leads_empty():
    r = client.get("/leads")
    assert r.status_code == 200
    assert isinstance(r.json(), list)
