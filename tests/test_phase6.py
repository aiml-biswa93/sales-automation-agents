"""
Phase 6 Tests — Docker / Production Config

These tests verify Docker configuration correctness WITHOUT needing
a running Docker daemon. They parse the config files and assert:

  - Dockerfile: multi-stage build, non-root user, health check, correct CMD
  - docker-compose.yml: correct service config, volumes, env_file, no baked secrets
  - .env.example: all required keys present, no real secrets
  - .dockerignore: secrets patterns excluded, __pycache__ excluded
  - requirements.txt: pinned versions (no bare package names), key packages present
  - api/main.py: load_dotenv() called at startup

Run: pytest tests/test_phase6.py -v
"""

import os
import re
import yaml
import pathlib

# ── Project root ──────────────────────────────────────────────────────────────
ROOT = pathlib.Path(__file__).parent.parent


# ══════════════════════════════════════════════════════════════════════════════
# Dockerfile
# ══════════════════════════════════════════════════════════════════════════════

def _dockerfile_text():
    return (ROOT / "Dockerfile").read_text()


def test_dockerfile_exists():
    assert (ROOT / "Dockerfile").exists(), "Dockerfile missing"


def test_dockerfile_multi_stage():
    """Multi-stage build: builder stage + runtime stage."""
    text = _dockerfile_text()
    stages = re.findall(r"^FROM\s+\S+\s+AS\s+(\w+)", text, re.MULTILINE | re.IGNORECASE)
    assert "builder"  in stages, f"No 'builder' stage in Dockerfile. Stages found: {stages}"
    assert "runtime" in stages, f"No 'runtime' stage in Dockerfile. Stages found: {stages}"


def test_dockerfile_non_root_user():
    """Container must run as a non-root user."""
    text = _dockerfile_text()
    # Must create a user and switch to it
    assert re.search(r"useradd\s+", text), "Dockerfile must create a non-root user (useradd)"
    assert re.search(r"^USER\s+(?!root)\w+", text, re.MULTILINE), \
        "Dockerfile must switch to a non-root USER"


def test_dockerfile_healthcheck():
    """HEALTHCHECK instruction must target /health endpoint."""
    text = _dockerfile_text()
    assert "HEALTHCHECK" in text, "Dockerfile must have a HEALTHCHECK instruction"
    assert "/health" in text, "HEALTHCHECK must curl /health"


def test_dockerfile_expose_8000():
    text = _dockerfile_text()
    assert "EXPOSE 8000" in text, "Dockerfile must EXPOSE 8000"


def test_dockerfile_no_reload_in_cmd():
    """--reload is a dev-only flag. Never use in production CMD."""
    text = _dockerfile_text()
    # CMD can span multiple lines via backslash continuation — find all CMD blocks
    has_cmd = re.search(r"^CMD\s+", text, re.MULTILINE)
    assert has_cmd, "Dockerfile must have a CMD instruction"
    # Extract everything from CMD to end of file and check no --reload appears
    cmd_section = text[has_cmd.start():]
    assert "--reload" not in cmd_section, \
        "Production CMD must NOT use --reload"


def test_dockerfile_workers_1():
    """
    --workers 1 is required because run_registry and _leads_db are in-process
    memory. Multiple workers = each has its own state (sharding bug).
    """
    text = _dockerfile_text()
    assert "--workers" in text and '"1"' in text, \
        "CMD must use --workers 1 (in-process state requires single worker)"


def test_dockerfile_no_baked_secrets():
    """No API keys, tokens, or passwords in the image."""
    text = _dockerfile_text()
    # Check only non-comment lines for baked-in secrets
    non_comment_lines = "\n".join(
        l for l in text.splitlines() if not l.strip().startswith("#")
    )
    secret_patterns = [
        r"sk-[A-Za-z0-9]{20,}",                # Real OpenAI key
        r"^ENV\s+OPENAI_API_KEY\s*=\s*\S+",    # ENV instruction baking key
        r"^ENV\s+PROXYCURL_API_KEY\s*=\s*\S+", # ENV instruction baking key
        r"^ENV\s+\w+_SECRET\s*=\s*\S+",        # Any secret ENV var
    ]
    for pattern in secret_patterns:
        assert not re.search(pattern, non_comment_lines, re.MULTILINE), \
            f"Possible secret baked into Dockerfile (pattern: {pattern})"


# ══════════════════════════════════════════════════════════════════════════════
# docker-compose.yml
# ══════════════════════════════════════════════════════════════════════════════

def _compose():
    return yaml.safe_load((ROOT / "docker-compose.yml").read_text())


def test_compose_exists():
    assert (ROOT / "docker-compose.yml").exists()


def test_compose_has_api_service():
    compose = _compose()
    assert "api" in compose["services"], "docker-compose must have an 'api' service"


def test_compose_api_exposes_8000():
    api = _compose()["services"]["api"]
    ports = api.get("ports", [])
    port_strings = [str(p) for p in ports]
    assert any("8000" in p for p in port_strings), \
        "api service must map port 8000"


def test_compose_api_uses_env_file():
    api = _compose()["services"]["api"]
    env_file = api.get("env_file", [])
    if isinstance(env_file, str):
        env_file = [env_file]
    assert any(".env" in str(f) for f in env_file), \
        "api service must use env_file: .env for secrets"


def test_compose_api_has_volume():
    api = _compose()["services"]["api"]
    volumes = api.get("volumes", [])
    assert volumes, "api service must mount at least one volume (for data persistence)"


def test_compose_volume_mounts_data_dir():
    api = _compose()["services"]["api"]
    volumes = [str(v) for v in api.get("volumes", [])]
    assert any("/app/data" in v for v in volumes), \
        "api service must mount a volume at /app/data (for checkpoints DB)"


def test_compose_has_named_volumes():
    compose = _compose()
    assert "volumes" in compose, "docker-compose must declare named volumes at top level"
    assert compose["volumes"], "named volumes block must not be empty"


def test_compose_no_source_mount():
    """
    '.:/app' would mount the entire source tree into the container —
    safe for dev but WRONG for production (bypasses the immutable image).
    """
    api = _compose()["services"]["api"]
    volumes = [str(v) for v in api.get("volumes", [])]
    bad = [v for v in volumes if v.startswith(".:/app") or v.startswith("./:/app")]
    assert not bad, \
        f"Production compose must NOT mount source tree into container: {bad}"


def test_compose_api_has_healthcheck():
    api = _compose()["services"]["api"]
    assert "healthcheck" in api, "api service must have a healthcheck"
    hc = api["healthcheck"]
    test_cmd = " ".join(hc.get("test", []))
    assert "/health" in test_cmd, "api healthcheck must target /health"


def test_compose_no_separate_mcp_containers():
    """
    MCP servers run as stdio subprocesses — NOT separate containers.
    Separate MCP containers would use TCP/network transport which is
    incompatible with our ClientSession(stdio) implementation.
    """
    compose = _compose()
    mcp_services = [k for k in compose["services"] if "mcp" in k.lower()]
    assert not mcp_services, \
        f"MCP servers must run as subprocesses, not containers: {mcp_services}"


# ══════════════════════════════════════════════════════════════════════════════
# .env.example
# ══════════════════════════════════════════════════════════════════════════════

def _env_example_text():
    return (ROOT / ".env.example").read_text()


def test_env_example_exists():
    assert (ROOT / ".env.example").exists(), ".env.example must exist"


def test_env_example_has_required_keys():
    text = _env_example_text()
    required_keys = [
        "OPENAI_API_KEY",
        "PROXYCURL_API_KEY",
        "USE_MCP_RESEARCHER",
        "CHECKPOINT_ENABLED",
        "CHECKPOINT_DB_PATH",
    ]
    for key in required_keys:
        assert key in text, f".env.example missing key: {key}"


def test_env_example_no_real_openai_key():
    """The example file must not contain a real OpenAI key."""
    text = _env_example_text()
    real_key = re.search(r"OPENAI_API_KEY\s*=\s*sk-[A-Za-z0-9]{20,}", text)
    assert not real_key, ".env.example must not contain a real OpenAI API key"


def test_env_example_checkpoint_db_under_data():
    text = _env_example_text()
    assert "/app/data/" in text, \
        "CHECKPOINT_DB_PATH in .env.example should be under /app/data/ (the mounted volume)"


# ══════════════════════════════════════════════════════════════════════════════
# .dockerignore
# ══════════════════════════════════════════════════════════════════════════════

def _dockerignore_text():
    return (ROOT / ".dockerignore").read_text()


def test_dockerignore_exists():
    assert (ROOT / ".dockerignore").exists()


def test_dockerignore_excludes_pycache():
    text = _dockerignore_text()
    assert "__pycache__" in text, ".dockerignore must exclude __pycache__"


def test_dockerignore_excludes_dotenv():
    text = _dockerignore_text()
    assert ".env" in text, ".dockerignore must exclude .env (secrets)"


def test_dockerignore_excludes_venv():
    text = _dockerignore_text()
    assert any(v in text for v in (".venv", "venv/")), \
        ".dockerignore must exclude virtual environment directories"


def test_dockerignore_excludes_git():
    text = _dockerignore_text()
    assert ".git/" in text, ".dockerignore must exclude .git/"


def test_dockerignore_excludes_tests():
    text = _dockerignore_text()
    assert "tests/" in text, ".dockerignore must exclude tests/ (not needed in production image)"


# ══════════════════════════════════════════════════════════════════════════════
# requirements.txt
# ══════════════════════════════════════════════════════════════════════════════

def _requirements_lines():
    lines = (ROOT / "requirements.txt").read_text().splitlines()
    return [l.strip() for l in lines if l.strip() and not l.strip().startswith("#")]


def test_requirements_all_pinned():
    """Every package must be pinned to an exact version (==)."""
    for line in _requirements_lines():
        # Skip extras like package[extra]==version
        name = re.split(r"[=\[\]<>!]", line)[0]
        assert "==" in line, \
            f"requirements.txt: '{line}' is not pinned. Use '==' for reproducible builds."


def test_requirements_has_core_packages():
    text = (ROOT / "requirements.txt").read_text()
    required = ["fastapi", "uvicorn", "langgraph", "mcp", "pydantic", "aiosqlite"]
    for pkg in required:
        assert pkg in text.lower(), f"requirements.txt missing: {pkg}"


def test_requirements_has_sse_starlette():
    text = (ROOT / "requirements.txt").read_text()
    assert "sse-starlette" in text, "requirements.txt must include sse-starlette"


def test_requirements_has_python_dotenv():
    text = (ROOT / "requirements.txt").read_text()
    assert "python-dotenv" in text, "requirements.txt must include python-dotenv"


def test_requirements_has_langgraph_checkpoint_sqlite():
    text = (ROOT / "requirements.txt").read_text()
    assert "langgraph-checkpoint-sqlite" in text, \
        "requirements.txt must include langgraph-checkpoint-sqlite (AsyncSqliteSaver)"


# ══════════════════════════════════════════════════════════════════════════════
# api/main.py — load_dotenv at startup
# ══════════════════════════════════════════════════════════════════════════════

def test_main_calls_load_dotenv():
    """
    api/main.py must call load_dotenv() so .env is loaded in dev mode.
    In Docker, env vars are injected directly — load_dotenv() is a no-op.
    """
    text = (ROOT / "api" / "main.py").read_text()
    assert "load_dotenv" in text, \
        "api/main.py must call load_dotenv() (from python-dotenv)"
    assert "from dotenv import load_dotenv" in text or \
           "from python_dotenv import load_dotenv" in text, \
        "api/main.py must import load_dotenv from dotenv"


def test_main_load_dotenv_before_app_creation():
    """
    load_dotenv() must be called BEFORE the FastAPI app is created so
    env vars are available when routers and lifespan handlers initialise.
    """
    text = (ROOT / "api" / "main.py").read_text()
    dotenv_pos = text.find("load_dotenv()")
    app_pos    = text.find("app = FastAPI(")
    assert dotenv_pos != -1, "load_dotenv() not found in api/main.py"
    assert app_pos    != -1, "app = FastAPI() not found in api/main.py"
    assert dotenv_pos < app_pos, \
        "load_dotenv() must appear before app = FastAPI() in api/main.py"


# ══════════════════════════════════════════════════════════════════════════════
# Makefile
# ══════════════════════════════════════════════════════════════════════════════

def test_makefile_exists():
    assert (ROOT / "Makefile").exists(), "Makefile missing"


def test_makefile_has_key_targets():
    text = (ROOT / "Makefile").read_text()
    required_targets = ["build", "up", "down", "test", "logs"]
    for target in required_targets:
        assert f"{target}:" in text, f"Makefile missing target: {target}"
