-- The events of docs/events.md in PostgreSQL, only for the benchmark. The columns of each table are
-- in the order of the rows that arrive.
-- Partitions by month and an index for each kind of query, as its documentation recommends for
-- large tables that grow by time. The enums are the closest to the LowCardinality of ClickHouse.
CREATE TYPE decision AS ENUM ('approve', 'review', 'decline');
CREATE TYPE label_status AS ENUM ('confirmed_fraud', 'withdrawn');
CREATE TYPE category AS ENUM (
    'entertainment', 'food_dining', 'gas_transport', 'grocery_net', 'grocery_pos', 'health_fitness',
    'home', 'kids_pets', 'misc_net', 'misc_pos', 'personal_care', 'shopping_net', 'shopping_pos',
    'travel'
);

CREATE TABLE transactions (
    trans_num text NOT NULL,
    card_id bigint NOT NULL,
    trans_date_trans_time timestamp NOT NULL,
    amt double precision NOT NULL,
    category category NOT NULL,
    lat double precision NOT NULL,
    long double precision NOT NULL,
    merch_lat double precision NOT NULL,
    merch_long double precision NOT NULL,
    version smallint,
    sent_at timestamptz,
    producer text,
    arrived_at timestamptz NOT NULL,
    -- The key of a partitioned table needs the column of the partition, which never changes.
    PRIMARY KEY (trans_num, trans_date_trans_time)
) PARTITION BY RANGE (trans_date_trans_time);

CREATE TABLE predictions (
    version smallint NOT NULL,
    request_id uuid NOT NULL,
    occurred_at timestamp NOT NULL,
    sent_at timestamptz NOT NULL,
    producer text NOT NULL,
    process_id uuid NOT NULL,
    sequence bigint NOT NULL,
    transaction_id text NOT NULL,
    card_id bigint NOT NULL,
    score double precision NOT NULL,
    decision decision NOT NULL,
    review_threshold double precision,
    decline_threshold double precision,
    model_name text NOT NULL,
    model_version bigint NOT NULL,
    model_digest text NOT NULL,
    latest_known_transaction timestamp,
    arrived_at timestamptz NOT NULL,
    amt double precision NOT NULL,
    category category NOT NULL,
    card_count_1h bigint NOT NULL,
    card_amount_sum_1h double precision NOT NULL,
    card_amount_mean_1h double precision,
    card_count_1d bigint NOT NULL,
    card_amount_sum_1d double precision NOT NULL,
    card_amount_mean_1d double precision,
    card_count_7d bigint NOT NULL,
    card_amount_sum_7d double precision NOT NULL,
    card_amount_mean_7d double precision,
    card_count_30d bigint NOT NULL,
    card_amount_sum_30d double precision NOT NULL,
    card_amount_mean_30d double precision,
    card_seconds_since_last double precision,
    distance_to_merchant_km double precision NOT NULL,
    hour_of_day smallint NOT NULL,
    PRIMARY KEY (request_id, occurred_at)
) PARTITION BY RANGE (occurred_at);

CREATE INDEX ON predictions (model_name, model_version, occurred_at) INCLUDE (decision, score);
CREATE INDEX ON predictions (transaction_id);
CREATE INDEX ON predictions (card_id, occurred_at DESC);
CREATE INDEX ON predictions (producer, process_id, sequence);
CREATE INDEX ON predictions USING brin (arrived_at) WITH (autosummarize = on);

CREATE TABLE labels (
    version smallint NOT NULL,
    transaction_id text NOT NULL,
    revision integer NOT NULL,
    occurred_at timestamp NOT NULL,
    known_at timestamp NOT NULL,
    sent_at timestamptz NOT NULL,
    producer text NOT NULL,
    status label_status NOT NULL,
    arrived_at timestamptz NOT NULL,
    PRIMARY KEY (transaction_id, revision)
);

CREATE TABLE batch_features (
    transaction_id text NOT NULL,
    occurred_at timestamp NOT NULL,
    amt double precision NOT NULL,
    category category NOT NULL,
    card_count_1h bigint NOT NULL,
    card_amount_sum_1h double precision NOT NULL,
    card_amount_mean_1h double precision,
    card_count_1d bigint NOT NULL,
    card_amount_sum_1d double precision NOT NULL,
    card_amount_mean_1d double precision,
    card_count_7d bigint NOT NULL,
    card_amount_sum_7d double precision NOT NULL,
    card_amount_mean_7d double precision,
    card_count_30d bigint NOT NULL,
    card_amount_sum_30d double precision NOT NULL,
    card_amount_mean_30d double precision,
    card_seconds_since_last double precision,
    distance_to_merchant_km double precision NOT NULL,
    hour_of_day smallint NOT NULL,
    PRIMARY KEY (transaction_id, occurred_at)
) PARTITION BY RANGE (occurred_at);

CREATE INDEX ON batch_features USING brin (occurred_at) WITH (autosummarize = on);

-- From before the first event to after the last one. An event outside of them is refused.
DO $$
DECLARE
    parent text;
    month date;
BEGIN
    FOREACH parent IN ARRAY ARRAY['transactions', 'predictions', 'batch_features'] LOOP
        FOR month IN SELECT generate_series(date '2020-12-01', date '2022-12-01', '1 month') LOOP
            EXECUTE format(
                'CREATE TABLE %I PARTITION OF %I FOR VALUES FROM (%L) TO (%L)',
                parent || to_char(month, '_YYYY_MM'), parent, month, month + interval '1 month'
            );
        END LOOP;
    END LOOP;
END $$;
