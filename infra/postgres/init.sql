-- Run once as a superuser (Docker does this on first start).
-- app_owner: owns the schema, runs migrations.
-- app_user:  used by the API and workers. Not superuser, not owner, no BYPASSRLS,
--            so Row-Level Security always applies to it.
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_owner') THEN
    CREATE ROLE app_owner LOGIN PASSWORD 'app_owner' NOSUPERUSER NOBYPASSRLS;
  END IF;
  -- app_resolver: NOLOGIN. Owns the webhook resolver functions; can read ONLY the
  -- id/org_id columns needed to map a webhook to an org (column grants + role policy).
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_resolver') THEN
    CREATE ROLE app_resolver NOLOGIN NOSUPERUSER NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_user') THEN
    CREATE ROLE app_user LOGIN PASSWORD 'app_user' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
  END IF;
END $$;

GRANT app_resolver TO app_owner;

SELECT 'CREATE DATABASE collect OWNER app_owner'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'collect')\gexec

\connect collect
ALTER SCHEMA public OWNER TO app_owner;
GRANT USAGE ON SCHEMA public TO app_user, app_resolver;
