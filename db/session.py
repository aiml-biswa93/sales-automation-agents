"""
Sales Automation Agents — Async Database Session

Creates an asyncpg-backed async SQLAlchemy engine.
DATABASE_URL is read from the environment (injected by Docker / GCP Secret Manager).

Usage in FastAPI:
    from db.session import get_session

    @app.get("/leads")
    async def list_leads(session: AsyncSession = Depends(get_session)):
        ...
"""

from __future__ import annotations

import os
from contextlib import asynccontextmanager
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# ── Engine ────────────────────────────────────────────────────────────────
# DATABASE_URL format: postgresql+asyncpg://user:pass@host:5432/dbname
DATABASE_URL: str = os.environ.get(
    "DATABASE_URL",
    "postgresql+asyncpg://postgres:postgres@localhost:5432/sales_agents",
)

engine = create_async_engine(
    DATABASE_URL,
    echo=False,          # set to True to log all SQL
    pool_size=5,
    max_overflow=10,
    pool_pre_ping=True,  # reconnect if connection dropped
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
    autocommit=False,
)


# ── FastAPI dependency ────────────────────────────────────────────────────
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """
    FastAPI dependency that yields an async DB session.
    Session is committed on success, rolled back on exception.
    """
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# ── RLS context manager ───────────────────────────────────────────────────
@asynccontextmanager
async def rls_session(org_id: str) -> AsyncGenerator[AsyncSession, None]:
    """
    Yields an AsyncSession with PostgreSQL RLS configured for the given org.

    Sets app.current_org_id so all RLS policies enforce tenant isolation:
        CREATE POLICY leads_org_isolation ON leads
            USING (org_id = current_setting('app.current_org_id')::uuid);

    Usage:
        async with rls_session(org_id) as session:
            result = await session.execute(select(Lead))
    """
    async with AsyncSessionLocal() as session:
        # Set the org context for this transaction
        await session.execute(
            f"SET LOCAL app.current_org_id = '{org_id}'"
        )
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise
