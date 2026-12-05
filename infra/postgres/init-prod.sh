#!/bin/sh
# Runs once, the first time the bundled Postgres container starts (empty data volume).
# Same roles as init.sql, but passwords come from the environment instead of being hard-coded.
set -eu
: "${APP_OWNER_PASSWORD:?set APP_OWNER_PASSWORD}"
: "${APP_USER_PASSWORD:?set APP_USER_PASSWORD}"

psql -v ON_ERROR_STOP=1 --username "${POSTGRES_USER:-postgres}" --dbname "${POSTGRES_DB:-postgres}" \
     -v owner_pw="$APP_OWNER_PASSWORD" -v user_pw="$APP_USER_PASSWORD" <<'SQL'
SELECT format('CREATE ROLE app_owner LOGIN PASSWORD %L NOSUPERUSER NOBYPASSRLS', :'owner_pw')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_owner')\gexec
SELECT 'CREATE ROLE app_resolver NOLOGIN NOSUPERUSER NOBYPASSRLS'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_resolver')\gexec
SELECT format('CREATE ROLE app_user LOGIN PASSWORD %L NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE', :'user_pw')
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'app_user')\gexec
GRANT app_resolver TO app_owner;
SELECT 'CREATE DATABASE collect OWNER app_owner'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'collect')\gexec
\connect collect
ALTER SCHEMA public OWNER TO app_owner;
GRANT USAGE ON SCHEMA public TO app_user, app_resolver;
SQL
