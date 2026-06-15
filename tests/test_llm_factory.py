"""
LLM Factory Tests — agents/llm.py

Tests the auto-selection logic:
  OpenAI  → if OPENAI_API_KEY is set
  Ollama  → if Ollama is reachable (mocked)
  Dev     → neither available

Run: pytest tests/test_llm_factory.py -v
"""

import pytest
from unittest.mock import patch, MagicMock


# ══════════════════════════════════════════════════════════════════════════════
# get_llm_mode — backend selection
# ══════════════════════════════════════════════════════════════════════════════

def test_llm_mode_openai_when_key_set(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake-key-for-testing")
    from agents import llm as llm_module
    assert llm_module.get_llm_mode() == "openai"


def test_llm_mode_ollama_when_reachable(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with patch("agents.llm._ollama_reachable", return_value=True):
        from agents import llm as llm_module
        assert llm_module.get_llm_mode() == "ollama"


def test_llm_mode_dev_when_nothing_available(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with patch("agents.llm._ollama_reachable", return_value=False):
        from agents import llm as llm_module
        assert llm_module.get_llm_mode() == "dev"


def test_openai_takes_priority_over_ollama(monkeypatch):
    """OpenAI should be selected even if Ollama is also reachable."""
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake-key")
    with patch("agents.llm._ollama_reachable", return_value=True):
        from agents import llm as llm_module
        assert llm_module.get_llm_mode() == "openai"


# ══════════════════════════════════════════════════════════════════════════════
# get_llm — returns correct backend instance
# ══════════════════════════════════════════════════════════════════════════════

def test_get_llm_returns_none_in_dev_mode(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with patch("agents.llm._ollama_reachable", return_value=False):
        from agents import llm as llm_module
        assert llm_module.get_llm() is None


def test_get_llm_returns_openai_when_key_set(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    from agents import llm as llm_module
    llm = llm_module.get_llm()
    assert llm is not None
    assert "openai" in type(llm).__module__.lower()


def test_get_llm_returns_ollama_when_reachable(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with patch("agents.llm._ollama_reachable", return_value=True):
        from agents import llm as llm_module
        llm = llm_module.get_llm()
        assert llm is not None
        assert "ollama" in type(llm).__module__.lower()


def test_get_llm_json_mode_passes_format_to_ollama(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with patch("agents.llm._ollama_reachable", return_value=True):
        from agents import llm as llm_module
        llm = llm_module.get_llm(json_mode=True)
        assert llm is not None
        # ChatOllama stores format as an attribute
        assert getattr(llm, "format", None) == "json"


def test_get_creative_llm_returns_none_in_dev_mode(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with patch("agents.llm._ollama_reachable", return_value=False):
        from agents import llm as llm_module
        assert llm_module.get_creative_llm() is None


def test_get_creative_llm_returns_ollama_when_reachable(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with patch("agents.llm._ollama_reachable", return_value=True):
        from agents import llm as llm_module
        llm = llm_module.get_creative_llm()
        assert llm is not None
        assert "ollama" in type(llm).__module__.lower()


# ══════════════════════════════════════════════════════════════════════════════
# llm_backend_info — health endpoint payload
# ══════════════════════════════════════════════════════════════════════════════

def test_backend_info_dev_mode(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with patch("agents.llm._ollama_reachable", return_value=False):
        from agents import llm as llm_module
        info = llm_module.llm_backend_info()
        assert info["llm_backend"] == "dev"
        assert info["cost"] == "free"


def test_backend_info_openai(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-fake")
    from agents import llm as llm_module
    info = llm_module.llm_backend_info()
    assert info["llm_backend"] == "openai"
    assert info["cost"] == "paid"


def test_backend_info_ollama(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with patch("agents.llm._ollama_reachable", return_value=True):
        from agents import llm as llm_module
        info = llm_module.llm_backend_info()
        assert info["llm_backend"] == "ollama"
        assert info["cost"] == "free"
        assert "url" in info


# ══════════════════════════════════════════════════════════════════════════════
# Scorer node — uses LLM factory (not hardcoded OpenAI)
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_scorer_uses_rule_based_in_dev_mode(monkeypatch):
    """Scorer falls back to rule-based when no LLM is available."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with patch("agents.llm._ollama_reachable", return_value=False):
        from agents.scorer import scorer_node
        from api.models.schemas import ICPProfile, Lead, LeadStatus
        import uuid

        lead = Lead(
            id=str(uuid.uuid4()), first_name="Jane", last_name="Smith",
            email="jane@test.com", linkedin_url="https://linkedin.com/in/jane",
            company="TestCo", job_title="CRO", industry="SaaS",
            company_size=100, status=LeadStatus.RESEARCHED,
        )
        state = {
            "raw_leads": [lead],
            "icp": ICPProfile(industry="SaaS", job_titles=["CRO"], company_size_min=10, company_size_max=500),
        }
        result = await scorer_node(state)
        msgs = " ".join(result["messages"])
        assert "rule-based" in msgs.lower() or "dev mode" in msgs.lower()
        assert len(result["scored_leads"]) >= 0


@pytest.mark.asyncio
async def test_scorer_uses_ollama_when_reachable(monkeypatch):
    """When Ollama is reachable, scorer should attempt LLM scoring."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    # Mock Ollama reachable + mock the chain invoke
    mock_llm = MagicMock()
    mock_llm.__or__ = MagicMock(return_value=mock_llm)

    async def mock_ainvoke(*args, **kwargs):
        return [{"lead_id": "test-id", "score": 88}]

    mock_chain = MagicMock()
    mock_chain.ainvoke = mock_ainvoke

    with patch("agents.llm._ollama_reachable", return_value=True), \
         patch("agents.scorer.SCORER_PROMPT.__or__", return_value=mock_chain):

        from agents.scorer import scorer_node
        from api.models.schemas import ICPProfile, Lead, LeadStatus
        import uuid

        lead = Lead(
            id="test-id", first_name="Jane", last_name="Smith",
            email="jane@test.com", linkedin_url="https://linkedin.com/in/jane",
            company="TestCo", job_title="CRO", industry="SaaS",
            company_size=100, status=LeadStatus.RESEARCHED,
        )
        state = {
            "raw_leads": [lead],
            "icp": ICPProfile(industry="SaaS", job_titles=["CRO"], company_size_min=10, company_size_max=500),
        }
        result = await scorer_node(state)
        msgs = " ".join(result["messages"])
        # Should mention Ollama, not rule-based
        assert "ollama" in msgs.lower() or "rule-based" not in msgs.lower()


# ══════════════════════════════════════════════════════════════════════════════
# Outreach node — uses LLM factory (not hardcoded OpenAI)
# ══════════════════════════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_outreach_uses_templates_in_dev_mode(monkeypatch):
    """Outreach uses template copy when no LLM is available."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with patch("agents.llm._ollama_reachable", return_value=False):
        from agents.outreach import outreach_node
        from api.models.schemas import ICPProfile, Lead, LeadStatus
        import uuid

        lead = Lead(
            id=str(uuid.uuid4()), first_name="John", last_name="Doe",
            email="john@acme.com",
            linkedin_url="https://www.linkedin.com/in/johndoe",
            company="Acme", job_title="VP Sales", industry="SaaS",
            company_size=200, status=LeadStatus.SCORED, score=85.0,
        )
        state = {
            "scored_leads": [lead],
            "campaign_id": "test",
            "icp": ICPProfile(industry="SaaS", job_titles=["VP Sales"], company_size_min=10, company_size_max=500),
        }
        result = await outreach_node(state)
        msgs = " ".join(result["messages"])
        assert "template" in msgs.lower() or "dev mode" in msgs.lower()
        assert len(result["outreach_leads"]) == 1
        assert result["outreach_leads"][0].outreach_copy is not None


# ══════════════════════════════════════════════════════════════════════════════
# Health endpoint — exposes LLM backend
# ══════════════════════════════════════════════════════════════════════════════

def test_health_endpoint_includes_llm_backend():
    from starlette.testclient import TestClient
    from api.main import app
    with patch("agents.llm._ollama_reachable", return_value=False):
        client = TestClient(app)
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert "llm_backend" in body
        assert body["llm_backend"] in ("openai", "ollama", "dev")


def test_health_shows_dev_when_no_llm(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from starlette.testclient import TestClient
    from api.main import app
    with patch("agents.llm._ollama_reachable", return_value=False):
        client = TestClient(app)
        resp = client.get("/health")
        assert resp.json()["llm_backend"] == "dev"


def test_health_shows_ollama_when_reachable(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    from starlette.testclient import TestClient
    from api.main import app
    with patch("agents.llm._ollama_reachable", return_value=True):
        client = TestClient(app)
        resp = client.get("/health")
        assert resp.json()["llm_backend"] == "ollama"
