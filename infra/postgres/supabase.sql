-- Supabase (prod): run once in the SQL editor as `postgres`. Replace both passwords first
-- (long random strings; keep them in your password manager, never in git).
-- Same roles as infra/postgres/init.sql, but Supabase keeps `public` owned by pg_database_owner,
-- so app_owner gets CREATE on it instead of ownership.
DO $$
BEGIN
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_owner') THEN
    CREATE ROLE app_owner LOGIN PASSWORD 'CHANGE-ME-owner' NOSUPERUSER NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_resolver') THEN
    CREATE ROLE app_resolver NOLOGIN NOSUPERUSER NOBYPASSRLS;
  END IF;
  IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_user') THEN
    CREATE ROLE app_user LOGIN PASSWORD 'CHANGE-ME-user' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
  END IF;
END $$;

GRANT app_resolver TO app_owner;
GRANT USAGE, CREATE ON SCHEMA public TO app_owner;
GRANT USAGE, CREATE ON SCHEMA public TO app_resolver;  -- needed to own the resolver functions
GRANT USAGE ON SCHEMA public TO app_user;
