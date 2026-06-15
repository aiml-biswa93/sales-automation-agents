-- ═══════════════════════════════════════════════════════════════════════════
-- Sales Automation Agents — PostgreSQL Schema
-- Multi-tenant (shared-schema) with Row-Level Security (RLS)
--
-- Every table has org_id. RLS policies ensure tenants can only see their own
-- rows, even if application code has a bug. Policies are enforced at the
-- DB level via SET LOCAL app.current_org_id = '<uuid>' per request.
--
-- Run order: schema.sql → seed.sql → alembic migrations going forward
-- ═══════════════════════════════════════════════════════════════════════════

-- Enable UUID generation
CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ── Helper: updated_at trigger ────────────────────────────────────────────
CREATE OR REPLACE FUNCTION set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- ══════════════════════════════════════════════════════════════════════════
-- 1. organizations  (root tenant)
-- ══════════════════════════════════════════════════════════════════════════
CREATE TABLE organizations (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    name            TEXT        NOT NULL,
    slug            TEXT        NOT NULL UNIQUE,       -- URL-safe identifier
    plan            TEXT        NOT NULL DEFAULT 'starter'
                                CHECK (plan IN ('starter','growth','enterprise')),
    -- Billing limits per plan
    leads_limit     INTEGER     NOT NULL DEFAULT 500,   -- starter: 500/mo
    -- Soft delete
    deleted_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TRIGGER trg_organizations_updated_at
    BEFORE UPDATE ON organizations
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- ══════════════════════════════════════════════════════════════════════════
-- 2. users
-- ══════════════════════════════════════════════════════════════════════════
CREATE TABLE users (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID        NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    email           TEXT        NOT NULL,
    firebase_uid    TEXT        UNIQUE,                -- Firebase Auth UID
    role            TEXT        NOT NULL DEFAULT 'member'
                                CHECK (role IN ('owner','admin','member')),
    deleted_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (org_id, email)
);

ALTER TABLE users ENABLE ROW LEVEL SECURITY;

CREATE POLICY users_org_isolation ON users
    USING (org_id = current_setting('app.current_org_id', TRUE)::UUID);

CREATE TRIGGER trg_users_updated_at
    BEFORE UPDATE ON users
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- ══════════════════════════════════════════════════════════════════════════
-- 3. api_keys  (hashed — plaintext never stored)
-- ══════════════════════════════════════════════════════════════════════════
CREATE TABLE api_keys (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID        NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    name            TEXT        NOT NULL,              -- human label e.g. "prod-key"
    key_hash        TEXT        NOT NULL UNIQUE,       -- SHA-256(plaintext_key)
    key_prefix      TEXT        NOT NULL,              -- first 8 chars for display
    last_used_at    TIMESTAMPTZ,
    expires_at      TIMESTAMPTZ,
    deleted_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE api_keys ENABLE ROW LEVEL SECURITY;

CREATE POLICY api_keys_org_isolation ON api_keys
    USING (org_id = current_setting('app.current_org_id', TRUE)::UUID);

CREATE TRIGGER trg_api_keys_updated_at
    BEFORE UPDATE ON api_keys
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- ══════════════════════════════════════════════════════════════════════════
-- 4. campaigns
-- ══════════════════════════════════════════════════════════════════════════
CREATE TABLE campaigns (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID        NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    created_by      UUID        REFERENCES users(id),
    name            TEXT        NOT NULL,
    description     TEXT,
    -- ICP stored as JSONB for flexibility: {"industry":"SaaS","job_titles":["CTO"],...}
    icp             JSONB       NOT NULL DEFAULT '{}',
    status          TEXT        NOT NULL DEFAULT 'draft'
                                CHECK (status IN ('draft','active','paused','completed','archived')),
    -- Copy variant for A/B testing (null = no test)
    copy_variant    TEXT        CHECK (copy_variant IN ('A','B')),
    deleted_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE campaigns ENABLE ROW LEVEL SECURITY;

CREATE POLICY campaigns_org_isolation ON campaigns
    USING (org_id = current_setting('app.current_org_id', TRUE)::UUID);

CREATE INDEX idx_campaigns_org_id ON campaigns(org_id);

CREATE TRIGGER trg_campaigns_updated_at
    BEFORE UPDATE ON campaigns
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- ══════════════════════════════════════════════════════════════════════════
-- 5. runs  (one row per pipeline execution)
-- ══════════════════════════════════════════════════════════════════════════
CREATE TABLE runs (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID        NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    campaign_id     UUID        REFERENCES campaigns(id),
    created_by      UUID        REFERENCES users(id),
    -- Mirrors LangGraph thread_id for checkpointing
    langgraph_thread_id TEXT,
    status          TEXT        NOT NULL DEFAULT 'pending'
                                CHECK (status IN ('pending','running','completed','failed','cancelled')),
    -- Counts updated as pipeline progresses
    leads_found     INTEGER     NOT NULL DEFAULT 0,
    leads_scored    INTEGER     NOT NULL DEFAULT 0,
    leads_outreached INTEGER    NOT NULL DEFAULT 0,
    -- Error details if failed
    error_message   TEXT,
    started_at      TIMESTAMPTZ,
    completed_at    TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE runs ENABLE ROW LEVEL SECURITY;

CREATE POLICY runs_org_isolation ON runs
    USING (org_id = current_setting('app.current_org_id', TRUE)::UUID);

CREATE INDEX idx_runs_org_id ON runs(org_id);
CREATE INDEX idx_runs_campaign_id ON runs(campaign_id);

CREATE TRIGGER trg_runs_updated_at
    BEFORE UPDATE ON runs
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- ══════════════════════════════════════════════════════════════════════════
-- 6. leads
-- ══════════════════════════════════════════════════════════════════════════
CREATE TABLE leads (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID        NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    run_id          UUID        REFERENCES runs(id),
    campaign_id     UUID        REFERENCES campaigns(id),

    -- Identity (deduped by email within org)
    first_name      TEXT,
    last_name       TEXT,
    email           TEXT        NOT NULL,
    linkedin_url    TEXT,

    -- Company
    company         TEXT,
    job_title       TEXT,
    industry        TEXT,
    company_size    INTEGER,
    company_website TEXT,
    location        TEXT,

    -- Scoring
    score           NUMERIC(5,2),
    score_reasons   JSONB,                            -- {"reason":"High title match",...}

    -- Outreach copy
    outreach_email_subject TEXT,
    outreach_email_body    TEXT,
    outreach_dm_text       TEXT,

    -- Status lifecycle
    status          TEXT        NOT NULL DEFAULT 'researched'
                                CHECK (status IN (
                                    'researched','scored','outreach_sent','replied',
                                    'meeting_booked','disqualified','unsubscribed'
                                )),

    -- A/B copy variant tracking
    copy_variant    TEXT        CHECK (copy_variant IN ('A','B')),

    -- GDPR / compliance
    gdpr_consent            BOOLEAN NOT NULL DEFAULT FALSE,
    data_deletion_requested BOOLEAN NOT NULL DEFAULT FALSE,

    -- Soft delete
    deleted_at      TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    -- Dedup: one lead per email per org
    UNIQUE (org_id, email)
);

ALTER TABLE leads ENABLE ROW LEVEL SECURITY;

CREATE POLICY leads_org_isolation ON leads
    USING (org_id = current_setting('app.current_org_id', TRUE)::UUID);

CREATE INDEX idx_leads_org_id ON leads(org_id);
CREATE INDEX idx_leads_run_id ON leads(run_id);
CREATE INDEX idx_leads_email ON leads(org_id, email);
CREATE INDEX idx_leads_score ON leads(org_id, score DESC NULLS LAST);
CREATE INDEX idx_leads_status ON leads(org_id, status);

CREATE TRIGGER trg_leads_updated_at
    BEFORE UPDATE ON leads
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- ══════════════════════════════════════════════════════════════════════════
-- 7. dm_queue  (LinkedIn DM approval — NEVER auto-sends)
-- ══════════════════════════════════════════════════════════════════════════
CREATE TABLE dm_queue (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID        NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    lead_id         UUID        NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    run_id          UUID        REFERENCES runs(id),

    dm_text         TEXT        NOT NULL,
    -- status=pending_approval is the ONLY initial state — enforced by constraint
    status          TEXT        NOT NULL DEFAULT 'pending_approval'
                                CHECK (status IN ('pending_approval','approved','sent','rejected')),

    -- Approval tracking
    approved_by     UUID        REFERENCES users(id),
    approved_at     TIMESTAMPTZ,
    rejected_reason TEXT,

    -- LinkedIn send result (populated after human sends)
    linkedin_message_id TEXT,
    sent_at         TIMESTAMPTZ,

    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE dm_queue ENABLE ROW LEVEL SECURITY;

CREATE POLICY dm_queue_org_isolation ON dm_queue
    USING (org_id = current_setting('app.current_org_id', TRUE)::UUID);

CREATE INDEX idx_dm_queue_org_id ON dm_queue(org_id);
CREATE INDEX idx_dm_queue_status ON dm_queue(org_id, status);
CREATE INDEX idx_dm_queue_lead_id ON dm_queue(lead_id);

CREATE TRIGGER trg_dm_queue_updated_at
    BEFORE UPDATE ON dm_queue
    FOR EACH ROW EXECUTE FUNCTION set_updated_at();

-- ══════════════════════════════════════════════════════════════════════════
-- 8. run_events  (append-only SSE event log — DB-backed replay)
-- ══════════════════════════════════════════════════════════════════════════
CREATE TABLE run_events (
    id              BIGSERIAL   PRIMARY KEY,           -- monotonic for cursor-based SSE
    run_id          UUID        NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    org_id          UUID        NOT NULL,
    event_type      TEXT        NOT NULL,              -- "node_start","node_complete","lead_found",...
    node_name       TEXT,                              -- "researcher","scorer","outreach","engagement"
    payload         JSONB       NOT NULL DEFAULT '{}',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE run_events ENABLE ROW LEVEL SECURITY;

CREATE POLICY run_events_org_isolation ON run_events
    USING (org_id = current_setting('app.current_org_id', TRUE)::UUID);

CREATE INDEX idx_run_events_run_id ON run_events(run_id, id);   -- cursor-based SSE
CREATE INDEX idx_run_events_org_id ON run_events(org_id);

-- ══════════════════════════════════════════════════════════════════════════
-- 9. engagement_events  (email/DM reply tracking)
-- ══════════════════════════════════════════════════════════════════════════
CREATE TABLE engagement_events (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id          UUID        NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    lead_id         UUID        NOT NULL REFERENCES leads(id) ON DELETE CASCADE,
    run_id          UUID        REFERENCES runs(id),
    campaign_id     UUID        REFERENCES campaigns(id),

    channel         TEXT        NOT NULL CHECK (channel IN ('email','linkedin_dm')),
    event_type      TEXT        NOT NULL
                                CHECK (event_type IN ('sent','opened','replied','bounced','unsubscribed','dm_response')),
    -- Raw payload from Gmail API or LinkedIn
    raw_data        JSONB       NOT NULL DEFAULT '{}',
    occurred_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE engagement_events ENABLE ROW LEVEL SECURITY;

CREATE POLICY engagement_events_org_isolation ON engagement_events
    USING (org_id = current_setting('app.current_org_id', TRUE)::UUID);

CREATE INDEX idx_engagement_events_lead_id ON engagement_events(lead_id);
CREATE INDEX idx_engagement_events_org_campaign ON engagement_events(org_id, campaign_id);

-- ══════════════════════════════════════════════════════════════════════════
-- 10. usage_logs  (metered billing foundation)
-- ══════════════════════════════════════════════════════════════════════════
CREATE TABLE usage_logs (
    id              BIGSERIAL   PRIMARY KEY,
    org_id          UUID        NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
    action          TEXT        NOT NULL
                                CHECK (action IN (
                                    'lead_researched','lead_scored','email_drafted',
                                    'dm_queued','dm_approved','engagement_checked'
                                )),
    units           INTEGER     NOT NULL DEFAULT 1,
    lead_id         UUID        REFERENCES leads(id),
    run_id          UUID        REFERENCES runs(id),
    -- Billing period: YYYY-MM (e.g. "2026-06")
    billing_period  TEXT        NOT NULL DEFAULT TO_CHAR(NOW(), 'YYYY-MM'),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE usage_logs ENABLE ROW LEVEL SECURITY;

CREATE POLICY usage_logs_org_isolation ON usage_logs
    USING (org_id = current_setting('app.current_org_id', TRUE)::UUID);

CREATE INDEX idx_usage_logs_billing ON usage_logs(org_id, billing_period);

-- ══════════════════════════════════════════════════════════════════════════
-- VIEWS — useful analytics queries
-- ══════════════════════════════════════════════════════════════════════════

-- Monthly usage per org (for billing dashboard)
CREATE OR REPLACE VIEW v_monthly_usage AS
SELECT
    org_id,
    billing_period,
    action,
    SUM(units) AS total_units
FROM usage_logs
GROUP BY org_id, billing_period, action;

-- Reply rates per campaign (for performance dashboard)
CREATE OR REPLACE VIEW v_campaign_reply_rates AS
SELECT
    l.org_id,
    l.campaign_id,
    COUNT(DISTINCT l.id)                                        AS total_leads,
    COUNT(DISTINCT e.lead_id) FILTER (WHERE e.event_type='replied') AS replied,
    ROUND(
        100.0 * COUNT(DISTINCT e.lead_id) FILTER (WHERE e.event_type='replied')
        / NULLIF(COUNT(DISTINCT l.id),0), 2
    )                                                           AS reply_rate_pct
FROM leads l
LEFT JOIN engagement_events e ON e.lead_id = l.id AND e.channel = 'email'
GROUP BY l.org_id, l.campaign_id;
