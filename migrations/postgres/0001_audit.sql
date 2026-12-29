-- Who did what. It accepts new rows and no change, also from the owner of the table.
CREATE SCHEMA audit;

CREATE TABLE audit.entries (
    entry_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    -- The user that entered, which the ones below cannot write themselves.
    actor text NOT NULL DEFAULT session_user,
    action text NOT NULL CHECK (action <> ''),
    subject text NOT NULL CHECK (subject <> ''),
    details jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(details) = 'object')
);

CREATE FUNCTION audit.refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'The audit only accepts new rows' USING ERRCODE = 'insufficient_privilege';
END
$$;

CREATE TRIGGER only_new_rows BEFORE UPDATE OR DELETE OR TRUNCATE ON audit.entries
FOR EACH STATEMENT EXECUTE FUNCTION audit.refuse_change();

GRANT USAGE ON SCHEMA audit TO monitoring, approver;
GRANT SELECT, INSERT (action, subject, details) ON audit.entries TO monitoring, approver;
