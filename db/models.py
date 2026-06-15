"""
Sales Automation Agents — SQLAlchemy 2.x Async ORM Models

Uses mapped_column() declarative style (SQLAlchemy 2.0+) with asyncpg.
All models mirror schema.sql exactly.

Usage:
    from db.models import Lead, Campaign, Run, DmQueue
    from db.session import get_session
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, ForeignKey,
    Index, Integer, Numeric, String, Text, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.sql import func


# ── Base ──────────────────────────────────────────────────────────────────
class Base(DeclarativeBase):
    pass


# ── Mixin: common timestamps ──────────────────────────────────────────────
class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        server_default=func.now(), onupdate=func.now(), nullable=False
    )


# ══════════════════════════════════════════════════════════════════════════
# Organization
# ══════════════════════════════════════════════════════════════════════════
class Organization(TimestampMixin, Base):
    __tablename__ = "organizations"

    id:           Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    name:         Mapped[str]       = mapped_column(Text, nullable=False)
    slug:         Mapped[str]       = mapped_column(Text, nullable=False, unique=True)
    plan:         Mapped[str]       = mapped_column(
        String(20), nullable=False, default="starter"
    )
    leads_limit:  Mapped[int]       = mapped_column(Integer, nullable=False, default=500)
    deleted_at:   Mapped[Optional[datetime]]

    # Relationships
    users:        Mapped[list["User"]]     = relationship(back_populates="org")
    campaigns:    Mapped[list["Campaign"]] = relationship(back_populates="org")
    runs:         Mapped[list["Run"]]      = relationship(back_populates="org")
    leads:        Mapped[list["Lead"]]     = relationship(back_populates="org")

    __table_args__ = (
        CheckConstraint(
            "plan IN ('starter','growth','enterprise')",
            name="ck_organizations_plan",
        ),
    )


# ══════════════════════════════════════════════════════════════════════════
# User
# ══════════════════════════════════════════════════════════════════════════
class User(TimestampMixin, Base):
    __tablename__ = "users"

    id:           Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id:       Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    email:        Mapped[str]       = mapped_column(Text, nullable=False)
    firebase_uid: Mapped[Optional[str]] = mapped_column(Text, unique=True)
    role:         Mapped[str]       = mapped_column(
        String(20), nullable=False, default="member"
    )
    deleted_at:   Mapped[Optional[datetime]]

    org:          Mapped["Organization"] = relationship(back_populates="users")

    __table_args__ = (
        UniqueConstraint("org_id", "email", name="uq_users_org_email"),
        CheckConstraint(
            "role IN ('owner','admin','member')", name="ck_users_role"
        ),
    )


# ══════════════════════════════════════════════════════════════════════════
# Campaign
# ══════════════════════════════════════════════════════════════════════════
class Campaign(TimestampMixin, Base):
    __tablename__ = "campaigns"

    id:           Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id:       Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    created_by:   Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    name:         Mapped[str]       = mapped_column(Text, nullable=False)
    description:  Mapped[Optional[str]]
    icp:          Mapped[dict]      = mapped_column(JSONB, nullable=False, default=dict)
    status:       Mapped[str]       = mapped_column(
        String(20), nullable=False, default="draft"
    )
    copy_variant: Mapped[Optional[str]]
    deleted_at:   Mapped[Optional[datetime]]

    org:          Mapped["Organization"] = relationship(back_populates="campaigns")
    runs:         Mapped[list["Run"]]    = relationship(back_populates="campaign")
    leads:        Mapped[list["Lead"]]   = relationship(back_populates="campaign")

    __table_args__ = (
        Index("idx_campaigns_org_id", "org_id"),
        CheckConstraint(
            "status IN ('draft','active','paused','completed','archived')",
            name="ck_campaigns_status",
        ),
    )


# ══════════════════════════════════════════════════════════════════════════
# Run
# ══════════════════════════════════════════════════════════════════════════
class Run(TimestampMixin, Base):
    __tablename__ = "runs"

    id:                   Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id:               Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    campaign_id:          Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id")
    )
    created_by:           Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    langgraph_thread_id:  Mapped[Optional[str]]
    status:               Mapped[str] = mapped_column(
        String(20), nullable=False, default="pending"
    )
    leads_found:          Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    leads_scored:         Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    leads_outreached:     Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_message:        Mapped[Optional[str]]
    started_at:           Mapped[Optional[datetime]]
    completed_at:         Mapped[Optional[datetime]]

    org:      Mapped["Organization"]  = relationship(back_populates="runs")
    campaign: Mapped[Optional["Campaign"]] = relationship(back_populates="runs")
    leads:    Mapped[list["Lead"]]    = relationship(back_populates="run")
    events:   Mapped[list["RunEvent"]] = relationship(back_populates="run")

    __table_args__ = (
        Index("idx_runs_org_id", "org_id"),
        Index("idx_runs_campaign_id", "campaign_id"),
        CheckConstraint(
            "status IN ('pending','running','completed','failed','cancelled')",
            name="ck_runs_status",
        ),
    )


# ══════════════════════════════════════════════════════════════════════════
# Lead
# ══════════════════════════════════════════════════════════════════════════
class Lead(TimestampMixin, Base):
    __tablename__ = "leads"

    id:                     Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id:                 Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    run_id:                 Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("runs.id")
    )
    campaign_id:            Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id")
    )

    # Identity
    first_name:             Mapped[Optional[str]]
    last_name:              Mapped[Optional[str]]
    email:                  Mapped[str]  = mapped_column(Text, nullable=False)
    linkedin_url:           Mapped[Optional[str]]

    # Company
    company:                Mapped[Optional[str]]
    job_title:              Mapped[Optional[str]]
    industry:               Mapped[Optional[str]]
    company_size:           Mapped[Optional[int]]
    company_website:        Mapped[Optional[str]]
    location:               Mapped[Optional[str]]

    # Scoring
    score:                  Mapped[Optional[float]] = mapped_column(Numeric(5, 2))
    score_reasons:          Mapped[Optional[dict]]  = mapped_column(JSONB)

    # Outreach
    outreach_email_subject: Mapped[Optional[str]]
    outreach_email_body:    Mapped[Optional[str]]
    outreach_dm_text:       Mapped[Optional[str]]

    # Status
    status:                 Mapped[str] = mapped_column(
        String(30), nullable=False, default="researched"
    )
    copy_variant:           Mapped[Optional[str]]

    # Compliance
    gdpr_consent:                Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    data_deletion_requested:     Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    deleted_at:             Mapped[Optional[datetime]]

    # Relationships
    org:      Mapped["Organization"]     = relationship(back_populates="leads")
    run:      Mapped[Optional["Run"]]    = relationship(back_populates="leads")
    campaign: Mapped[Optional["Campaign"]] = relationship(back_populates="leads")
    dm_items: Mapped[list["DmQueue"]]    = relationship(back_populates="lead")
    engagement_events: Mapped[list["EngagementEvent"]] = relationship(back_populates="lead")

    __table_args__ = (
        UniqueConstraint("org_id", "email", name="uq_leads_org_email"),
        Index("idx_leads_org_id", "org_id"),
        Index("idx_leads_run_id", "run_id"),
        Index("idx_leads_email", "org_id", "email"),
        Index("idx_leads_score", "org_id", "score"),
        Index("idx_leads_status", "org_id", "status"),
    )


# ══════════════════════════════════════════════════════════════════════════
# DmQueue  — LinkedIn DM approval (status always starts as pending_approval)
# ══════════════════════════════════════════════════════════════════════════
class DmQueue(TimestampMixin, Base):
    __tablename__ = "dm_queue"

    id:                  Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id:              Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    lead_id:             Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE"), nullable=False
    )
    run_id:              Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("runs.id")
    )
    dm_text:             Mapped[str]  = mapped_column(Text, nullable=False)
    status:              Mapped[str]  = mapped_column(
        String(30), nullable=False, default="pending_approval"
    )
    approved_by:         Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    approved_at:         Mapped[Optional[datetime]]
    rejected_reason:     Mapped[Optional[str]]
    linkedin_message_id: Mapped[Optional[str]]
    sent_at:             Mapped[Optional[datetime]]

    lead: Mapped["Lead"] = relationship(back_populates="dm_items")

    __table_args__ = (
        Index("idx_dm_queue_org_id", "org_id"),
        Index("idx_dm_queue_status", "org_id", "status"),
        Index("idx_dm_queue_lead_id", "lead_id"),
        CheckConstraint(
            "status IN ('pending_approval','approved','sent','rejected')",
            name="ck_dm_queue_status",
        ),
    )


# ══════════════════════════════════════════════════════════════════════════
# RunEvent  (append-only — BigSerial id for cursor-based SSE replay)
# ══════════════════════════════════════════════════════════════════════════
class RunEvent(Base):
    __tablename__ = "run_events"

    id:         Mapped[int]       = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    run_id:     Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
    )
    org_id:     Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    event_type: Mapped[str]       = mapped_column(Text, nullable=False)
    node_name:  Mapped[Optional[str]]
    payload:    Mapped[dict]      = mapped_column(JSONB, nullable=False, default=dict)
    created_at: Mapped[datetime]  = mapped_column(server_default=func.now(), nullable=False)

    run: Mapped["Run"] = relationship(back_populates="events")

    __table_args__ = (
        Index("idx_run_events_run_id", "run_id", "id"),
        Index("idx_run_events_org_id", "org_id"),
    )


# ══════════════════════════════════════════════════════════════════════════
# EngagementEvent  (email opens, replies, bounces, DM responses)
# ══════════════════════════════════════════════════════════════════════════
class EngagementEvent(Base):
    __tablename__ = "engagement_events"

    id:          Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    org_id:      Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    lead_id:     Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="CASCADE"), nullable=False
    )
    run_id:      Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("runs.id"))
    campaign_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("campaigns.id"))
    channel:     Mapped[str] = mapped_column(String(20), nullable=False)
    event_type:  Mapped[str] = mapped_column(String(30), nullable=False)
    raw_data:    Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)
    created_at:  Mapped[datetime] = mapped_column(server_default=func.now(), nullable=False)

    lead: Mapped["Lead"] = relationship(back_populates="engagement_events")

    __table_args__ = (
        Index("idx_engagement_events_lead_id", "lead_id"),
        Index("idx_engagement_events_org_campaign", "org_id", "campaign_id"),
    )


# ══════════════════════════════════════════════════════════════════════════
# UsageLog  (metered billing — SUM(units) per billing_period)
# ══════════════════════════════════════════════════════════════════════════
class UsageLog(Base):
    __tablename__ = "usage_logs"

    id:             Mapped[int]       = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    org_id:         Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    action:         Mapped[str]       = mapped_column(Text, nullable=False)
    units:          Mapped[int]       = mapped_column(Integer, nullable=False, default=1)
    lead_id:        Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("leads.id"))
    run_id:         Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("runs.id"))
    billing_period: Mapped[str]       = mapped_column(Text, nullable=False)
    created_at:     Mapped[datetime]  = mapped_column(server_default=func.now(), nullable=False)

    __table_args__ = (
        Index("idx_usage_logs_billing", "org_id", "billing_period"),
    )
