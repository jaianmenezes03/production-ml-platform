-- The queries of docs/plans/phase-6.md. Both files have the same names and give the same columns.
-- A repeated event can stay in a table until a merge that may never come, so FINAL leaves it out.
-- {distribution} and {differences} are written by tools/benchmark_database_stores.py, one for each
-- feature.

-- name: round_trip
SELECT 1;

-- name: scores_by_hour
SELECT toStartOfHour(occurred_at) AS hour, decision, count(), avg(score), min(score), max(score)
FROM events.predictions FINAL
WHERE model_name = {model:String} AND model_version = {version:Int64}
    AND occurred_at >= {start:DateTime64(6, 'UTC')} AND occurred_at < {end:DateTime64(6, 'UTC')}
GROUP BY hour, decision
ORDER BY hour, decision;

-- name: feature_distribution
SELECT count(), {distribution}
FROM events.predictions FINAL
WHERE model_name = {model:String} AND model_version = {version:Int64}
    AND occurred_at >= {start:DateTime64(6, 'UTC')} AND occurred_at < {end:DateTime64(6, 'UTC')};

-- name: predictions_with_labels
WITH known AS (
    SELECT transaction_id, argMax(status, revision) AS status
    FROM events.labels
    WHERE known_at <= {known:DateTime64(6, 'UTC')}
    GROUP BY transaction_id
)
SELECT
    toDate(p.occurred_at) AS day,
    p.features.category AS category,
    count(),
    countIf(k.status = 'confirmed_fraud'),
    countIf(k.status = 'confirmed_fraud' AND p.decision != 'approve'),
    sumOrNullIf(p.features.amt, k.status = 'confirmed_fraud' AND p.decision = 'approve')
FROM events.predictions AS p FINAL
LEFT JOIN known AS k ON k.transaction_id = p.transaction_id
WHERE p.model_name = {model:String} AND p.model_version = {version:Int64}
    AND p.occurred_at >= {start:DateTime64(6, 'UTC')} AND p.occurred_at < {end:DateTime64(6, 'UTC')}
GROUP BY day, category
ORDER BY day, category;

-- name: delay_of_last_hour
SELECT
    count(),
    max(arrived_at),
    quantilesExactInclusive(0.5, 0.95, 0.99)(delay),
    max(delay)
FROM (
    SELECT arrived_at, dateDiff('microsecond', sent_at, arrived_at) / 1e6 AS delay
    FROM events.predictions FINAL
    WHERE arrived_at >= {since:DateTime64(3, 'UTC')}
);

-- name: one_transaction
SELECT
    p.request_id, p.occurred_at, p.score, p.decision, p.model_version, p.features.card_count_1h,
    p.features.card_amount_sum_30d, p.features.distance_to_merchant_km, t.amt, t.category,
    t.merch_lat, t.merch_long, l.revision, l.status, l.known_at
FROM (
    SELECT * FROM events.predictions FINAL WHERE transaction_id = {transaction:String}
) AS p
LEFT JOIN (
    SELECT * FROM events.transactions FINAL WHERE trans_num = {transaction:String}
) AS t ON t.trans_num = p.transaction_id
LEFT JOIN (
    SELECT * FROM events.labels FINAL WHERE transaction_id = {transaction:String}
) AS l ON l.transaction_id = p.transaction_id
ORDER BY p.request_id, l.revision
SETTINGS join_use_nulls = 1;

-- name: latest_of_card
SELECT occurred_at, transaction_id, score, decision, features.amt, features.category
FROM events.predictions FINAL
WHERE card_id = {card:Int64}
ORDER BY occurred_at DESC, transaction_id
LIMIT 20;

-- name: service_against_batch
SELECT count(), {differences}
FROM (
    SELECT transaction_id, occurred_at, features
    FROM events.predictions FINAL
    WHERE model_name = {model:String} AND model_version = {version:Int64}
        AND occurred_at >= {start:DateTime64(6, 'UTC')} AND occurred_at < {end:DateTime64(6, 'UTC')}
) AS p
JOIN (
    SELECT *
    FROM evaluation.batch_features FINAL
    WHERE occurred_at >= {start:DateTime64(6, 'UTC')} AND occurred_at < {end:DateTime64(6, 'UTC')}
) AS b ON b.transaction_id = p.transaction_id AND b.occurred_at = p.occurred_at;

-- name: sequence_gaps
SELECT producer, process_id, count(), max(sequence) - min(sequence) + 1 - count()
FROM events.predictions FINAL
GROUP BY producer, process_id
ORDER BY producer, process_id;
