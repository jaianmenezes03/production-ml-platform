-- Added to the tables of migrations/clickhouse, only for the benchmark.
-- The second indexes of queries 5 and 6. They are measured apart, because the plan adds them only if
-- the measurement asks for it.
ALTER TABLE events.predictions ADD INDEX by_transaction transaction_id TYPE bloom_filter GRANULARITY 1;
ALTER TABLE events.predictions ADD INDEX by_card card_id TYPE bloom_filter GRANULARITY 1;
ALTER TABLE events.transactions ADD INDEX by_transaction trans_num TYPE bloom_filter GRANULARITY 1;

-- What the batch calculates, to compare with the features of the service.
CREATE TABLE evaluation.batch_features
(
    transaction_id String,
    occurred_at DateTime64(6, 'UTC'),
    amt Float64,
    category LowCardinality(String),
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
)
ENGINE = ReplacingMergeTree
PARTITION BY toYYYYMM(occurred_at)
ORDER BY (toStartOfHour(occurred_at), transaction_id);
