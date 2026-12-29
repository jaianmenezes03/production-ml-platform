-- The database and its users. tools/monitoring_stack.py runs it on every start, with a variable of
-- psql for each password, so running it again has to change nothing else.
SELECT 'CREATE DATABASE monitoring'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'monitoring') \gexec

SELECT format('CREATE ROLE %I', name) FROM unnest(ARRAY['migrations', 'monitoring', 'approver']) AS name
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = name) \gexec

ALTER ROLE migrations LOGIN PASSWORD :'migrations';
ALTER ROLE monitoring LOGIN PASSWORD :'monitoring';
ALTER ROLE approver LOGIN PASSWORD :'approver';

REVOKE ALL ON DATABASE monitoring, postgres, template1 FROM PUBLIC;
GRANT CONNECT ON DATABASE monitoring TO monitoring, approver;
ALTER DATABASE monitoring OWNER TO migrations;

\connect monitoring
-- Only the administrator can add it.
CREATE EXTENSION IF NOT EXISTS vector;
