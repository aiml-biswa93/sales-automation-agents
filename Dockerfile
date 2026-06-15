# ══════════════════════════════════════════════════════════════════════════════
# Sales Automation Agents — Production Dockerfile
#
# Multi-stage build:
#   builder  — installs Python deps (includes build tools, then discarded)
#   runtime  — lean python:3.11-slim image, non-root user, no build tools
#
# Usage (local):
#   docker build -t sales-agent .
#   docker run --env-file .env -p 8000:8000 -v $(pwd)/data:/app/data sales-agent
#
# Or via docker-compose (recommended):
#   docker compose up --build
#
# Secrets — NEVER baked into this image.
# All API keys / tokens are supplied at runtime via:
#   - .env file mounted by docker-compose (env_file: .env)
#   - Individual -e flags  (docker run -e OPENAI_API_KEY=...)
#   - Container orchestrator secrets  (K8s Secrets, ECS Secrets Manager, etc.)
# ══════════════════════════════════════════════════════════════════════════════

# ── Stage 1: Builder ──────────────────────────────────────────────────────────
FROM python:3.11-slim AS builder

# System build deps (gcc needed by some Python C-extensions)
RUN apt-get update && apt-get install -y --no-install-recommends \
        gcc \
        libffi-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build

# Copy only the requirements first — Docker layer cache: pip install only
# reruns when requirements.txt changes, not on every code change.
COPY requirements.txt .

RUN pip install --upgrade pip && \
    pip install --prefix=/install --no-cache-dir -r requirements.txt


# ── Stage 2: Runtime ─────────────────────────────────────────────────────────
FROM python:3.11-slim AS runtime

# Runtime system packages (keep tiny — no build tools)
RUN apt-get update && apt-get install -y --no-install-recommends \
        curl \
    && rm -rf /var/lib/apt/lists/*

# Non-root user — principle of least privilege
RUN useradd --create-home --shell /bin/bash appuser

WORKDIR /app

# Copy installed packages from builder stage
COPY --from=builder /install /usr/local

# Copy application source
COPY --chown=appuser:appuser . .

# /app/data — writable directory for:
#   - checkpoints.db (AsyncSqliteSaver)
#   - gmail_token.json (Gmail OAuth)
#   - Any other runtime state
# Mount a Docker volume here so data survives container restarts.
RUN mkdir -p /app/data && chown appuser:appuser /app/data

USER appuser

# Inform Docker which port the app listens on (documentation + compose wiring)
EXPOSE 8000

# Health check — Docker marks the container "unhealthy" if /health fails.
# Uvicorn must be accepting connections before the container is considered ready.
# --interval 30s   check every 30 s
# --timeout  10s   wait up to 10 s for a response
# --start-period 15s  grace period at startup (LangGraph imports are slow)
# --retries  3     fail after 3 consecutive bad checks
HEALTHCHECK --interval=30s --timeout=10s --start-period=15s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

# Production server:
#   --workers 1   REQUIRED — _leads_db and run_registry are in-process memory.
#                 Multiple workers = each has its own registry (state sharding).
#                 Scale horizontally with multiple containers + Redis instead.
#   --host 0.0.0.0  bind to all interfaces inside the container
#   --no-reload   never use --reload in production (inotify overhead + restarts)
CMD ["uvicorn", "api.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--workers", "1"]
