-- Qa (Qafloor) invite-only tenancy schema for Postgres.
--
-- Mirror of src/cashflow/tenancy.py (SQLite/WAL locally). Every table carries
-- tenant_id, and row-level security is enabled AND forced on every table.
--
-- Runtime contract:
--   * The application connects as a non-owner role WITHOUT bypassrls and,
--     per transaction, runs:  SET LOCAL app.tenant_id = '<tenant uuid>';
--     Tenant-scoped policies then only expose that tenant's rows. With no
--     app.tenant_id set, current_setting(..., true) is NULL and no tenant
--     row matches, so the default is deny.
--   * Operator operations that act before/without a tenant context (create
--     tenant, global kill switch, export, delete) run as a separate operator
--     role WITH bypassrls. Never give the application role bypassrls.
--   * Invite/session tokens are stored only as SHA-256 hashes (token_hash);
--     plaintext tokens never reach the database.
--   * audit_log is append-only under RLS: it has SELECT and INSERT policies
--     and deliberately no UPDATE or DELETE policy.

BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ---------------------------------------------------------------- tenants
-- tenant_id duplicates id so the "tenant_id on every table" rule and the
-- uniform RLS predicate hold for the tenant table itself.
CREATE TABLE IF NOT EXISTS tenants (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id      uuid NOT NULL UNIQUE,
    name           text NOT NULL CHECK (btrim(name) <> ''),
    status         text NOT NULL DEFAULT 'active'
                   CHECK (status IN ('active', 'disabled')),
    kill_switch    boolean NOT NULL DEFAULT false,
    daily_qa_quota integer NOT NULL CHECK (daily_qa_quota >= 0),
    expires_at     timestamptz NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    CHECK (tenant_id = id)
);

-- ------------------------------------------------------------ system flags
-- Global flags (e.g. the global kill switch) have tenant_id NULL; a partial
-- unique index keeps one row per global key, since UNIQUE treats NULLs as
-- distinct. Tenant-scoped flags use the (tenant_id, key) unique constraint.
CREATE TABLE IF NOT EXISTS system_flags (
    id         text PRIMARY KEY,
    tenant_id  uuid REFERENCES tenants (id) ON DELETE CASCADE,
    key        text NOT NULL,
    value      text NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, key)
);
CREATE UNIQUE INDEX IF NOT EXISTS system_flags_global_key_uidx
    ON system_flags (key) WHERE tenant_id IS NULL;

-- ------------------------------------------------------------------ users
CREATE TABLE IF NOT EXISTS users (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id  uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
    email      text NOT NULL CHECK (email = lower(email) AND email LIKE '%@%.%'),
    role       text NOT NULL CHECK (role IN ('viewer', 'director', 'owner')),
    -- Salted PBKDF2-HMAC-SHA256 hash, self-describing:
    --   pbkdf2_sha256$<iterations>$<salt>$<digest>
    -- NULL means the account predates password login or has not set one yet;
    -- such an account only gets access by accepting a fresh invite.
    password_hash text CHECK (
        password_hash IS NULL OR password_hash LIKE 'pbkdf2_sha256$%'
    ),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, email)
);

-- ---------------------------------------------------------------- invites
-- Single-use: accept flips used_at from NULL in the same UPDATE that checks
-- it (WHERE used_at IS NULL AND expires_at > now()), so reuse cannot race.
CREATE TABLE IF NOT EXISTS invites (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id  uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
    email      text NOT NULL CHECK (email = lower(email) AND email LIKE '%@%.%'),
    role       text NOT NULL CHECK (role IN ('viewer', 'director', 'owner')),
    token_hash text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    used_at    timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- --------------------------------------------------------------- sessions
CREATE TABLE IF NOT EXISTS sessions (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id  uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
    user_id    uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    token_hash text NOT NULL UNIQUE,
    expires_at timestamptz NOT NULL,
    revoked_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- ------------------------------------------------------------ quota usage
-- One row per tenant per UTC day. Consume with an atomic guarded UPDATE:
--   UPDATE quota_usage SET used = used + $n
--   WHERE tenant_id = $t AND usage_date = CURRENT_DATE
--     AND used + $n <= (SELECT daily_qa_quota FROM tenants WHERE id = $t);
-- Zero rows updated means the daily Qa quota is exhausted.
CREATE TABLE IF NOT EXISTS quota_usage (
    tenant_id  uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
    usage_date date NOT NULL,
    used       integer NOT NULL DEFAULT 0 CHECK (used >= 0),
    PRIMARY KEY (tenant_id, usage_date)
);

-- ------------------------------------------------------------------ packs
CREATE TABLE IF NOT EXISTS packs (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id  uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
    title      text NOT NULL,
    data       jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_by uuid REFERENCES users (id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- -------------------------------------------------------------- approvals
-- Director-only is enforced in the application role check (viewer denied);
-- RLS here guarantees the approval can only land in the actor's tenant.
CREATE TABLE IF NOT EXISTS approvals (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id      uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
    pack_id       uuid REFERENCES packs (id) ON DELETE CASCADE,
    actor_user_id uuid NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    decision      text NOT NULL CHECK (decision IN ('approved', 'rejected')),
    note          text NOT NULL DEFAULT '',
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- -------------------------------------------------------------- audit log
CREATE TABLE IF NOT EXISTS audit_log (
    id         uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id  uuid NOT NULL REFERENCES tenants (id) ON DELETE CASCADE,
    actor      text NOT NULL DEFAULT 'system',
    action     text NOT NULL,
    details    jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- indexes
CREATE INDEX IF NOT EXISTS idx_users_tenant     ON users (tenant_id);
CREATE INDEX IF NOT EXISTS idx_invites_tenant   ON invites (tenant_id);
CREATE INDEX IF NOT EXISTS idx_sessions_tenant  ON sessions (tenant_id);
CREATE INDEX IF NOT EXISTS idx_sessions_user    ON sessions (user_id);
CREATE INDEX IF NOT EXISTS idx_packs_tenant     ON packs (tenant_id);
CREATE INDEX IF NOT EXISTS idx_approvals_tenant ON approvals (tenant_id);
CREATE INDEX IF NOT EXISTS idx_audit_tenant     ON audit_log (tenant_id, created_at);

-- ------------------------------------------------- row-level security
-- Uniform predicate: the row's tenant is the transaction's app.tenant_id.
ALTER TABLE tenants      ENABLE ROW LEVEL SECURITY;
ALTER TABLE tenants      FORCE  ROW LEVEL SECURITY;
ALTER TABLE system_flags ENABLE ROW LEVEL SECURITY;
ALTER TABLE system_flags FORCE  ROW LEVEL SECURITY;
ALTER TABLE users        ENABLE ROW LEVEL SECURITY;
ALTER TABLE users        FORCE  ROW LEVEL SECURITY;
ALTER TABLE invites      ENABLE ROW LEVEL SECURITY;
ALTER TABLE invites      FORCE  ROW LEVEL SECURITY;
ALTER TABLE sessions     ENABLE ROW LEVEL SECURITY;
ALTER TABLE sessions     FORCE  ROW LEVEL SECURITY;
ALTER TABLE quota_usage  ENABLE ROW LEVEL SECURITY;
ALTER TABLE quota_usage  FORCE  ROW LEVEL SECURITY;
ALTER TABLE packs        ENABLE ROW LEVEL SECURITY;
ALTER TABLE packs        FORCE  ROW LEVEL SECURITY;
ALTER TABLE approvals    ENABLE ROW LEVEL SECURITY;
ALTER TABLE approvals    FORCE  ROW LEVEL SECURITY;
ALTER TABLE audit_log    ENABLE ROW LEVEL SECURITY;
ALTER TABLE audit_log    FORCE  ROW LEVEL SECURITY;

DROP POLICY IF EXISTS tenants_isolation ON tenants;
CREATE POLICY tenants_isolation ON tenants
    USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid);

-- Global flags (tenant_id NULL, e.g. global kill switch) are readable by any
-- tenant context so the app can honour them, but only writable for the
-- caller's own tenant. Changing a global flag needs the operator role.
DROP POLICY IF EXISTS system_flags_read ON system_flags;
CREATE POLICY system_flags_read ON system_flags
    FOR SELECT
    USING (tenant_id IS NULL
           OR tenant_id = current_setting('app.tenant_id', true)::uuid);
DROP POLICY IF EXISTS system_flags_write ON system_flags;
CREATE POLICY system_flags_write ON system_flags
    FOR ALL
    USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid);

DROP POLICY IF EXISTS users_isolation ON users;
CREATE POLICY users_isolation ON users
    USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid);

DROP POLICY IF EXISTS invites_isolation ON invites;
CREATE POLICY invites_isolation ON invites
    USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid);

DROP POLICY IF EXISTS sessions_isolation ON sessions;
CREATE POLICY sessions_isolation ON sessions
    USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid);

DROP POLICY IF EXISTS quota_usage_isolation ON quota_usage;
CREATE POLICY quota_usage_isolation ON quota_usage
    USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid);

DROP POLICY IF EXISTS packs_isolation ON packs;
CREATE POLICY packs_isolation ON packs
    USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid);

DROP POLICY IF EXISTS approvals_isolation ON approvals;
CREATE POLICY approvals_isolation ON approvals
    USING (tenant_id = current_setting('app.tenant_id', true)::uuid)
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid);

-- Append-only: SELECT + INSERT policies only. No UPDATE/DELETE policy means
-- RLS denies both for the application role.
DROP POLICY IF EXISTS audit_log_read ON audit_log;
CREATE POLICY audit_log_read ON audit_log
    FOR SELECT
    USING (tenant_id = current_setting('app.tenant_id', true)::uuid);
DROP POLICY IF EXISTS audit_log_append ON audit_log;
CREATE POLICY audit_log_append ON audit_log
    FOR INSERT
    WITH CHECK (tenant_id = current_setting('app.tenant_id', true)::uuid);

COMMIT;
