-- Phase 2: the only database user the agent is allowed to use.
-- Run this in the Neon SQL Editor while logged in as your admin (owner) role.
-- Replace the password and, if yours differs, the database name "neondb".

CREATE ROLE agent_readonly WITH LOGIN PASSWORD 'CHANGE_ME_long_random_password';

-- Access is granted at three levels: database, schema, tables.
GRANT CONNECT ON DATABASE neondb TO agent_readonly;
GRANT USAGE ON SCHEMA public TO agent_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO agent_readonly;

-- Tables you add later are readable too, without running GRANT again.
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO agent_readonly;

-- Make sure the role cannot create objects in the schema.
REVOKE CREATE ON SCHEMA public FROM agent_readonly;

-- Extra guards: sessions start read-only, and no query may run longer than 15 s.
ALTER ROLE agent_readonly SET default_transaction_read_only = on;
ALTER ROLE agent_readonly SET statement_timeout = '15s';