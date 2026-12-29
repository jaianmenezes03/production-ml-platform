-- One table for each contract in docs/events.md, with the same names.
-- A repeated event has the same key, so its rows become one when ClickHouse merges them. That can
-- take long or never happen, so a query never trusts it. The key and the partition only use values
-- that never change in an event.
-- `occurred_at` and `known_at` are simulated. The rows leave 90 days after they arrive.
-- Task 5 of the plan can still change the keys and the partitions.
CREATE TABLE IF NOT EXISTS events.transactions
(
    trans_num String,
    card_id Int64,
    trans_date_trans_time DateTime64(6, 'UTC'),
    amt Float64,
    category LowCardinality(String),
    lat Float64,
    long Float64,
    merch_lat Float64,
    merch_long Float64,
    -- Version 1 has none of these three.
    version Nullable(UInt8),
    sent_at Nullable(DateTime64(6, 'UTC')),
    producer LowCardinality(Nullable(String)),
    arrived_at DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(trans_date_trans_time)
ORDER BY (card_id, trans_date_trans_time, trans_num)
TTL toDateTime(arrived_at) + INTERVAL 90 DAY
SETTINGS non_replicated_deduplication_window = 1000;

CREATE TABLE IF NOT EXISTS events.predictions
(
    version UInt8,
    request_id UUID,
    occurred_at DateTime64(6, 'UTC'),
    sent_at DateTime64(6, 'UTC'),
    producer LowCardinality(String),
    process_id UUID,
    sequence Int64,
    transaction_id String,
    card_id Int64,
    score Float64,
    decision LowCardinality(String),
    review_threshold Nullable(Float64),
    decline_threshold Nullable(Float64),
    model_name LowCardinality(String),
    model_version Int64,
    model_digest LowCardinality(String),
    latest_known_transaction Nullable(DateTime64(6, 'UTC')),
    features Tuple(
        amt Float64,
        category String,
        card_count_1h Int64,
        card_amount_sum_1h Float64,
        card_amount_mean_1h Nullable(Float64),
        card_count_1d Int64,
        card_amount_sum_1d Float64,
        card_amount_mean_1d Nullable(Float64),
        card_count_7d Int64,
        card_amount_sum_7d Float64,
        card_amount_mean_7d Nullable(Float64),
        card_count_30d Int64,
        card_amount_sum_30d Float64,
        card_amount_mean_30d Nullable(Float64),
        card_seconds_since_last Nullable(Float64),
        distance_to_merchant_km Float64,
        hour_of_day UInt8
    ),
    arrived_at DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(occurred_at)
ORDER BY (model_name, model_version, toStartOfHour(occurred_at), transaction_id, request_id)
TTL toDateTime(arrived_at) + INTERVAL 90 DAY
SETTINGS non_replicated_deduplication_window = 1000;

CREATE TABLE IF NOT EXISTS events.labels
(
    version UInt8,
    transaction_id String,
    revision UInt32,
    occurred_at DateTime64(6, 'UTC'),
    known_at DateTime64(6, 'UTC'),
    sent_at DateTime64(6, 'UTC'),
    producer LowCardinality(String),
    status LowCardinality(String),
    arrived_at DateTime64(3, 'UTC') DEFAULT now64(3)
)
ENGINE = ReplacingMergeTree
ORDER BY (transaction_id, revision)
TTL toDateTime(arrived_at) + INTERVAL 90 DAY
SETTINGS non_replicated_deduplication_window = 1000;
