"""
Sales Automation Agents — RLS Middleware

Extracts org_id from the verified Firebase JWT and injects it into
every request's DB session via SET LOCAL app.current_org_id.

This ensures PostgreSQL Row-Level Security policies automatically
filter all queries to the current tenant's rows.

Flow:
    1. Client sends:  Authorization: Bearer <firebase_id_token>
    2. Middleware verifies token with Firebase Admin SDK
    3. Looks up user by firebase_uid → gets org_id
    4. Stores org_id in request.state.org_id
    5. Route handlers call get_rls_session(request) to get an org-scoped session
"""

from __future__ import annotations

import os
from typing import Optional

import structlog
from fastapi import HTTPException, Request, status
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

log = structlog.get_logger()

# Public routes that don't require authentication
_PUBLIC_PATHS = {"/", "/health", "/docs", "/openapi.json", "/redoc"}


class AuthMiddleware(BaseHTTPMiddleware):
    """
    Verifies Firebase ID token and populates request.state:
        request.state.org_id   — tenant UUID (str)
        request.state.user_id  — user UUID (str)
        request.state.role     — "owner" | "admin" | "member"
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.url.path in _PUBLIC_PATHS or request.url.path.startswith("/docs"):
            return await call_next(request)

        token = _extract_bearer(request)
        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing Authorization header",
            )

        firebase_uid = await _verify_firebase_token(token)
        if not firebase_uid:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired token",
            )

        # Look up user in DB to get org_id
        user = await _get_user_by_firebase_uid(firebase_uid)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User not found — please complete onboarding",
            )

        request.state.org_id  = str(user["org_id"])
        request.state.user_id = str(user["id"])
        request.state.role    = user["role"]

        return await call_next(request)


# ── FastAPI dependency: RLS-scoped DB session ─────────────────────────────
async def get_rls_session(request: Request):
    """
    FastAPI dependency that yields an AsyncSession with RLS set to the
    current user's org_id.

    Usage:
        @router.get("/leads")
        async def list_leads(session = Depends(get_rls_session)):
            result = await session.execute(select(Lead))
    """
    from db.session import AsyncSessionLocal

    org_id = getattr(request.state, "org_id", None)
    if not org_id:
        raise HTTPException(status_code=401, detail="Not authenticated")

    async with AsyncSessionLocal() as session:
        await session.execute(
            f"SET LOCAL app.current_org_id = '{org_id}'"
        )
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# ── Helpers ───────────────────────────────────────────────────────────────
def _extract_bearer(request: Request) -> Optional[str]:
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:]
    return None


async def _verify_firebase_token(token: str) -> Optional[str]:
    """
    Verifies a Firebase ID token and returns the firebase_uid.
    Falls back to a dev mode stub when FIREBASE_PROJECT_ID is not set.
    """
    project_id = os.getenv("FIREBASE_PROJECT_ID")
    if not project_id:
        # Dev mode: accept any token starting with "dev-"
        if token.startswith("dev-"):
            return token[4:]  # e.g. "dev-user123" → "user123"
        return None

    try:
        import firebase_admin
        from firebase_admin import auth as fb_auth, credentials

        if not firebase_admin._apps:
            cred = credentials.ApplicationDefault()
            firebase_admin.initialize_app(cred)

        decoded = fb_auth.verify_id_token(token)
        return decoded["uid"]
    except Exception as e:
        log.warning("Firebase token verification failed", error=str(e))
        return None


async def _get_user_by_firebase_uid(firebase_uid: str) -> Optional[dict]:
    """
    Looks up a user by Firebase UID.
    In dev mode (no DATABASE_URL), returns a stub for local testing.
    """
    db_url = os.getenv("DATABASE_URL")
    if not db_url or db_url.startswith("sqlite"):
        # Dev stub — works without a real Postgres instance
        import uuid
        return {
            "id":      uuid.uuid4(),
            "org_id":  uuid.UUID("00000000-0000-0000-0000-000000000001"),
            "role":    "owner",
        }

    from sqlalchemy import select, text
    from db.session import AsyncSessionLocal
    from db.models import User

    async with AsyncSessionLocal() as session:
        # RLS not set here — this is a cross-tenant lookup by firebase_uid
        result = await session.execute(
            select(User).where(User.firebase_uid == firebase_uid)
        )
        user = result.scalar_one_or_none()
        if not user:
            return None
        return {"id": user.id, "org_id": user.org_id, "role": user.role}
