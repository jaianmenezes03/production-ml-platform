-- Alerts, requests to train again and their approvals.
CREATE SCHEMA state;

CREATE TABLE state.alerts (
    alert_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    -- What the alert is about. The same job run twice finds the alert that it already opened.
    key text NOT NULL UNIQUE CHECK (key <> ''),
    severity text NOT NULL CHECK (severity IN ('warning', 'critical')),
    opened_at timestamptz NOT NULL DEFAULT now(),
    closed_at timestamptz CHECK (closed_at >= opened_at),
    -- Where the evidence is, such as the run and the period. Never a card or a transaction.
    evidence jsonb NOT NULL CHECK (jsonb_typeof(evidence) = 'object')
);

CREATE TABLE state.retraining_requests (
    request_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    key text NOT NULL UNIQUE CHECK (key <> ''),
    -- Drift and estimates are not here on purpose. They only open an alert (ADR-019).
    reason text NOT NULL CHECK (reason IN ('confirmed_loss', 'asked_by_a_person')),
    requested_by text NOT NULL DEFAULT session_user,
    requested_at timestamptz NOT NULL DEFAULT now(),
    evidence jsonb NOT NULL CHECK (jsonb_typeof(evidence) = 'object')
);

CREATE TABLE state.approvals (
    -- One decision for each request.
    request_id bigint PRIMARY KEY REFERENCES state.retraining_requests,
    decision text NOT NULL CHECK (decision IN ('approved', 'refused')),
    decided_by text NOT NULL DEFAULT session_user,
    decided_at timestamptz NOT NULL DEFAULT now(),
    note text NOT NULL CHECK (note <> '')
);

-- The times and the names of who asked and who decided come from the database.
GRANT USAGE ON SCHEMA state TO monitoring, approver;
GRANT SELECT ON ALL TABLES IN SCHEMA state TO monitoring, approver;
GRANT INSERT (key, severity, evidence), UPDATE (closed_at) ON state.alerts TO monitoring;
GRANT INSERT (key, reason, evidence) ON state.retraining_requests TO monitoring, approver;
GRANT INSERT (request_id, decision, note) ON state.approvals TO approver;
