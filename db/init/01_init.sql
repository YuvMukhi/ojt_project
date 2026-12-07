-- ==============================================================================
-- InsightForge PostgreSQL 16 Initialization
-- Three schemas in one database:
--   1. auth     -> owned by Better Auth (user, session, account, verification, jwks)
--   2. app      -> owned by FastAPI via Alembic
--   3. business -> seeded sample HR & Finance data, READ ONLY for query_ro
-- ==============================================================================

CREATE SCHEMA IF NOT EXISTS auth;
CREATE SCHEMA IF NOT EXISTS app;
CREATE SCHEMA IF NOT EXISTS business;

-- Create dedicated read-only user for LLM-generated SQL execution
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_catalog.pg_roles WHERE rolname = 'query_ro') THEN
        CREATE ROLE query_ro LOGIN PASSWORD 'query_ro_dev_password';
    END IF;
END
$$;

-- Revoke everything by default
REVOKE ALL ON DATABASE insightforge FROM query_ro;
REVOKE ALL ON SCHEMA public FROM query_ro;
REVOKE ALL ON SCHEMA auth FROM query_ro;
REVOKE ALL ON SCHEMA app FROM query_ro;

-- Grant CONNECT + USAGE on business schema only
GRANT CONNECT ON DATABASE insightforge TO query_ro;
GRANT USAGE ON SCHEMA business TO query_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA business TO query_ro;
ALTER DEFAULT PRIVILEGES IN SCHEMA business GRANT SELECT ON TABLES TO query_ro;

-- Enforce read-only transactions and statement timeout at the role level
ALTER ROLE query_ro SET default_transaction_read_only = on;
ALTER ROLE query_ro SET statement_timeout = '8s';
ALTER ROLE query_ro SET search_path = business;
