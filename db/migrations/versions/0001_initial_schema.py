"""Initial schema — all 10 tables with RLS

Revision ID: 0001
Revises:
Create Date: 2026-06-15
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Enable UUID extension
    op.execute('CREATE EXTENSION IF NOT EXISTS "pgcrypto"')

    # Updated_at trigger function
    op.execute("""
        CREATE OR REPLACE FUNCTION set_updated_at()
        RETURNS TRIGGER AS $$
        BEGIN
            NEW.updated_at = NOW();
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
    """)

    # ── organizations ────────────────────────────────────────────────────
    op.create_table(
        "organizations",
        sa.Column("id",           UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("name",         sa.Text,     nullable=False),
        sa.Column("slug",         sa.Text,     nullable=False, unique=True),
        sa.Column("plan",         sa.String(20), nullable=False, server_default="starter"),
        sa.Column("leads_limit",  sa.Integer,  nullable=False, server_default="500"),
        sa.Column("deleted_at",   sa.TIMESTAMP(timezone=True)),
        sa.Column("created_at",   sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.Column("updated_at",   sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.CheckConstraint("plan IN ('starter','growth','enterprise')", name="ck_organizations_plan"),
    )
    op.execute("""
        CREATE TRIGGER trg_organizations_updated_at
        BEFORE UPDATE ON organizations
        FOR EACH ROW EXECUTE FUNCTION set_updated_at()
    """)

    # ── users ────────────────────────────────────────────────────────────
    op.create_table(
        "users",
        sa.Column("id",           UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id",       UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("email",        sa.Text,   nullable=False),
        sa.Column("firebase_uid", sa.Text,   unique=True),
        sa.Column("role",         sa.String(20), nullable=False, server_default="member"),
        sa.Column("deleted_at",   sa.TIMESTAMP(timezone=True)),
        sa.Column("created_at",   sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.Column("updated_at",   sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.UniqueConstraint("org_id", "email", name="uq_users_org_email"),
        sa.CheckConstraint("role IN ('owner','admin','member')", name="ck_users_role"),
    )
    op.execute("ALTER TABLE users ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY users_org_isolation ON users
        USING (org_id = current_setting('app.current_org_id', TRUE)::UUID)
    """)
    op.execute("""
        CREATE TRIGGER trg_users_updated_at
        BEFORE UPDATE ON users
        FOR EACH ROW EXECUTE FUNCTION set_updated_at()
    """)

    # ── api_keys ─────────────────────────────────────────────────────────
    op.create_table(
        "api_keys",
        sa.Column("id",           UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id",       UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name",         sa.Text, nullable=False),
        sa.Column("key_hash",     sa.Text, nullable=False, unique=True),
        sa.Column("key_prefix",   sa.Text, nullable=False),
        sa.Column("last_used_at", sa.TIMESTAMP(timezone=True)),
        sa.Column("expires_at",   sa.TIMESTAMP(timezone=True)),
        sa.Column("deleted_at",   sa.TIMESTAMP(timezone=True)),
        sa.Column("created_at",   sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.Column("updated_at",   sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
    )
    op.execute("ALTER TABLE api_keys ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY api_keys_org_isolation ON api_keys
        USING (org_id = current_setting('app.current_org_id', TRUE)::UUID)
    """)

    # ── campaigns ────────────────────────────────────────────────────────
    op.create_table(
        "campaigns",
        sa.Column("id",           UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id",       UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_by",   UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.Column("name",         sa.Text, nullable=False),
        sa.Column("description",  sa.Text),
        sa.Column("icp",          JSONB, nullable=False, server_default="{}"),
        sa.Column("status",       sa.String(20), nullable=False, server_default="draft"),
        sa.Column("copy_variant", sa.Text),
        sa.Column("deleted_at",   sa.TIMESTAMP(timezone=True)),
        sa.Column("created_at",   sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.Column("updated_at",   sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.CheckConstraint("status IN ('draft','active','paused','completed','archived')", name="ck_campaigns_status"),
    )
    op.execute("ALTER TABLE campaigns ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY campaigns_org_isolation ON campaigns
        USING (org_id = current_setting('app.current_org_id', TRUE)::UUID)
    """)
    op.create_index("idx_campaigns_org_id", "campaigns", ["org_id"])
    op.execute("""
        CREATE TRIGGER trg_campaigns_updated_at
        BEFORE UPDATE ON campaigns
        FOR EACH ROW EXECUTE FUNCTION set_updated_at()
    """)

    # ── runs ─────────────────────────────────────────────────────────────
    op.create_table(
        "runs",
        sa.Column("id",                  UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id",              UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("campaign_id",         UUID(as_uuid=True), sa.ForeignKey("campaigns.id")),
        sa.Column("created_by",          UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.Column("langgraph_thread_id", sa.Text),
        sa.Column("status",              sa.String(20), nullable=False, server_default="pending"),
        sa.Column("leads_found",         sa.Integer, nullable=False, server_default="0"),
        sa.Column("leads_scored",        sa.Integer, nullable=False, server_default="0"),
        sa.Column("leads_outreached",    sa.Integer, nullable=False, server_default="0"),
        sa.Column("error_message",       sa.Text),
        sa.Column("started_at",          sa.TIMESTAMP(timezone=True)),
        sa.Column("completed_at",        sa.TIMESTAMP(timezone=True)),
        sa.Column("created_at",          sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.Column("updated_at",          sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.CheckConstraint("status IN ('pending','running','completed','failed','cancelled')", name="ck_runs_status"),
    )
    op.execute("ALTER TABLE runs ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY runs_org_isolation ON runs
        USING (org_id = current_setting('app.current_org_id', TRUE)::UUID)
    """)
    op.create_index("idx_runs_org_id", "runs", ["org_id"])
    op.create_index("idx_runs_campaign_id", "runs", ["campaign_id"])
    op.execute("""
        CREATE TRIGGER trg_runs_updated_at
        BEFORE UPDATE ON runs
        FOR EACH ROW EXECUTE FUNCTION set_updated_at()
    """)

    # ── leads ─────────────────────────────────────────────────────────────
    op.create_table(
        "leads",
        sa.Column("id",                      UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id",                  UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("run_id",                  UUID(as_uuid=True), sa.ForeignKey("runs.id")),
        sa.Column("campaign_id",             UUID(as_uuid=True), sa.ForeignKey("campaigns.id")),
        sa.Column("first_name",              sa.Text),
        sa.Column("last_name",               sa.Text),
        sa.Column("email",                   sa.Text, nullable=False),
        sa.Column("linkedin_url",            sa.Text),
        sa.Column("company",                 sa.Text),
        sa.Column("job_title",               sa.Text),
        sa.Column("industry",                sa.Text),
        sa.Column("company_size",            sa.Integer),
        sa.Column("company_website",         sa.Text),
        sa.Column("location",                sa.Text),
        sa.Column("score",                   sa.Numeric(5, 2)),
        sa.Column("score_reasons",           JSONB),
        sa.Column("outreach_email_subject",  sa.Text),
        sa.Column("outreach_email_body",     sa.Text),
        sa.Column("outreach_dm_text",        sa.Text),
        sa.Column("status",                  sa.String(30), nullable=False, server_default="researched"),
        sa.Column("copy_variant",            sa.Text),
        sa.Column("gdpr_consent",            sa.Boolean, nullable=False, server_default="false"),
        sa.Column("data_deletion_requested", sa.Boolean, nullable=False, server_default="false"),
        sa.Column("deleted_at",              sa.TIMESTAMP(timezone=True)),
        sa.Column("created_at",              sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.Column("updated_at",              sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.UniqueConstraint("org_id", "email", name="uq_leads_org_email"),
    )
    op.execute("ALTER TABLE leads ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY leads_org_isolation ON leads
        USING (org_id = current_setting('app.current_org_id', TRUE)::UUID)
    """)
    op.create_index("idx_leads_org_id", "leads", ["org_id"])
    op.create_index("idx_leads_run_id", "leads", ["run_id"])
    op.create_index("idx_leads_email", "leads", ["org_id", "email"])
    op.create_index("idx_leads_score", "leads", ["org_id", "score"])
    op.create_index("idx_leads_status", "leads", ["org_id", "status"])
    op.execute("""
        CREATE TRIGGER trg_leads_updated_at
        BEFORE UPDATE ON leads
        FOR EACH ROW EXECUTE FUNCTION set_updated_at()
    """)

    # ── dm_queue ──────────────────────────────────────────────────────────
    op.create_table(
        "dm_queue",
        sa.Column("id",                  UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id",              UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lead_id",             UUID(as_uuid=True), sa.ForeignKey("leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("run_id",              UUID(as_uuid=True), sa.ForeignKey("runs.id")),
        sa.Column("dm_text",             sa.Text, nullable=False),
        sa.Column("status",              sa.String(30), nullable=False, server_default="pending_approval"),
        sa.Column("approved_by",         UUID(as_uuid=True), sa.ForeignKey("users.id")),
        sa.Column("approved_at",         sa.TIMESTAMP(timezone=True)),
        sa.Column("rejected_reason",     sa.Text),
        sa.Column("linkedin_message_id", sa.Text),
        sa.Column("sent_at",             sa.TIMESTAMP(timezone=True)),
        sa.Column("created_at",          sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.Column("updated_at",          sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.CheckConstraint("status IN ('pending_approval','approved','sent','rejected')", name="ck_dm_queue_status"),
    )
    op.execute("ALTER TABLE dm_queue ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY dm_queue_org_isolation ON dm_queue
        USING (org_id = current_setting('app.current_org_id', TRUE)::UUID)
    """)
    op.create_index("idx_dm_queue_org_id", "dm_queue", ["org_id"])
    op.create_index("idx_dm_queue_status", "dm_queue", ["org_id", "status"])
    op.create_index("idx_dm_queue_lead_id", "dm_queue", ["lead_id"])
    op.execute("""
        CREATE TRIGGER trg_dm_queue_updated_at
        BEFORE UPDATE ON dm_queue
        FOR EACH ROW EXECUTE FUNCTION set_updated_at()
    """)

    # ── run_events ────────────────────────────────────────────────────────
    op.create_table(
        "run_events",
        sa.Column("id",         sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("run_id",     UUID(as_uuid=True), sa.ForeignKey("runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("org_id",     UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.Text, nullable=False),
        sa.Column("node_name",  sa.Text),
        sa.Column("payload",    JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
    )
    op.execute("ALTER TABLE run_events ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY run_events_org_isolation ON run_events
        USING (org_id = current_setting('app.current_org_id', TRUE)::UUID)
    """)
    op.create_index("idx_run_events_run_id", "run_events", ["run_id", "id"])
    op.create_index("idx_run_events_org_id", "run_events", ["org_id"])

    # ── engagement_events ─────────────────────────────────────────────────
    op.create_table(
        "engagement_events",
        sa.Column("id",          UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("org_id",      UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lead_id",     UUID(as_uuid=True), sa.ForeignKey("leads.id", ondelete="CASCADE"), nullable=False),
        sa.Column("run_id",      UUID(as_uuid=True), sa.ForeignKey("runs.id")),
        sa.Column("campaign_id", UUID(as_uuid=True), sa.ForeignKey("campaigns.id")),
        sa.Column("channel",     sa.String(20), nullable=False),
        sa.Column("event_type",  sa.String(30), nullable=False),
        sa.Column("raw_data",    JSONB, nullable=False, server_default="{}"),
        sa.Column("occurred_at", sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
        sa.Column("created_at",  sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
    )
    op.execute("ALTER TABLE engagement_events ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY engagement_events_org_isolation ON engagement_events
        USING (org_id = current_setting('app.current_org_id', TRUE)::UUID)
    """)
    op.create_index("idx_engagement_events_lead_id", "engagement_events", ["lead_id"])
    op.create_index("idx_engagement_events_org_campaign", "engagement_events", ["org_id", "campaign_id"])

    # ── usage_logs ────────────────────────────────────────────────────────
    op.create_table(
        "usage_logs",
        sa.Column("id",             sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("org_id",         UUID(as_uuid=True), sa.ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("action",         sa.Text, nullable=False),
        sa.Column("units",          sa.Integer, nullable=False, server_default="1"),
        sa.Column("lead_id",        UUID(as_uuid=True), sa.ForeignKey("leads.id")),
        sa.Column("run_id",         UUID(as_uuid=True), sa.ForeignKey("runs.id")),
        sa.Column("billing_period", sa.Text, nullable=False),
        sa.Column("created_at",     sa.TIMESTAMP(timezone=True), server_default=sa.text("NOW()"), nullable=False),
    )
    op.execute("ALTER TABLE usage_logs ENABLE ROW LEVEL SECURITY")
    op.execute("""
        CREATE POLICY usage_logs_org_isolation ON usage_logs
        USING (org_id = current_setting('app.current_org_id', TRUE)::UUID)
    """)
    op.create_index("idx_usage_logs_billing", "usage_logs", ["org_id", "billing_period"])

    # ── Analytics views ───────────────────────────────────────────────────
    op.execute("""
        CREATE OR REPLACE VIEW v_monthly_usage AS
        SELECT org_id, billing_period, action, SUM(units) AS total_units
        FROM usage_logs GROUP BY org_id, billing_period, action
    """)
    op.execute("""
        CREATE OR REPLACE VIEW v_campaign_reply_rates AS
        SELECT
            l.org_id, l.campaign_id,
            COUNT(DISTINCT l.id) AS total_leads,
            COUNT(DISTINCT e.lead_id) FILTER (WHERE e.event_type='replied') AS replied,
            ROUND(
                100.0 * COUNT(DISTINCT e.lead_id) FILTER (WHERE e.event_type='replied')
                / NULLIF(COUNT(DISTINCT l.id),0), 2
            ) AS reply_rate_pct
        FROM leads l
        LEFT JOIN engagement_events e ON e.lead_id = l.id AND e.channel = 'email'
        GROUP BY l.org_id, l.campaign_id
    """)


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS v_campaign_reply_rates")
    op.execute("DROP VIEW IF EXISTS v_monthly_usage")
    for table in ["usage_logs","engagement_events","run_events",
                  "dm_queue","leads","runs","campaigns","api_keys","users","organizations"]:
        op.drop_table(table)
    op.execute("DROP FUNCTION IF EXISTS set_updated_at CASCADE")
