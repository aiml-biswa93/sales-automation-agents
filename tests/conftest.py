"""
conftest.py — shared pytest fixtures

Patches applied to ALL tests (autouse=True):
  1. CHECKPOINT_ENABLED=false  — skip SqliteSaver disk I/O in tests
  2. Run registry reset        — each test gets a clean slate
"""

import os
from unittest.mock import patch
import pytest


@pytest.fixture(autouse=True)
def disable_checkpointing(monkeypatch):
    """Disable SQLite checkpointing in all tests — no disk I/O."""
    monkeypatch.setenv("CHECKPOINT_ENABLED", "false")


@pytest.fixture(autouse=True)
def reset_run_registry():
    """Clear the run registry before each test to prevent state bleed."""
    from api.core import run_registry
    run_registry.clear_all()
    yield
    run_registry.clear_all()


@pytest.fixture(autouse=True)
def reset_leads_db():
    """Clear the in-memory leads store before each test."""
    import api.routes.leads as leads_module
    leads_module._leads_db.clear()
    yield
    leads_module._leads_db.clear()
