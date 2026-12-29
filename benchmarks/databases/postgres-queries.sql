-- The queries of docs/plans/phase-6.md. Both files have the same names and give the same columns.
-- A repeated event never enters a table here, so no query looks for one.
-- {distribution} and {differences} are written by tools/benchmark_database_stores.py, one for each
-- feature.

-- name: round_trip
SELECT 1;

-- name: scores_by_hour
SELECT date_trunc('hour', occurred_at) AS hour, decision, count(*), avg(score), min(score), max(score)
FROM predictions
WHERE model_name = %(model)s AND model_version = %(version)s
    AND occurred_at >= %(start)s AND occurred_at < %(end)s
GROUP BY 1, 2
ORDER BY 1, 2;

-- name: feature_distribution
SELECT count(*), {distribution}
FROM predictions
WHERE model_name = %(model)s AND model_version = %(version)s
    AND occurred_at >= %(start)s AND occurred_at < %(end)s;

-- name: predictions_with_labels
WITH known AS (
    SELECT DISTINCT ON (transaction_id) transaction_id, status
    FROM labels
    WHERE known_at <= %(known)s
    ORDER BY transaction_id, revision DESC
)
SELECT
    p.occurred_at::date AS day,
    p.category,
    count(*),
    count(*) FILTER (WHERE k.status = 'confirmed_fraud'),
    count(*) FILTER (WHERE k.status = 'confirmed_fraud' AND p.decision <> 'approve'),
    sum(p.amt) FILTER (WHERE k.status = 'confirmed_fraud' AND p.decision = 'approve')
FROM predictions AS p
LEFT JOIN known AS k USING (transaction_id)
WHERE p.model_name = %(model)s AND p.model_version = %(version)s
    AND p.occurred_at >= %(start)s AND p.occurred_at < %(end)s
GROUP BY 1, 2
ORDER BY 1, 2;

-- name: delay_of_last_hour
SELECT
    count(*),
    max(arrived_at),
    percentile_cont(ARRAY[0.5, 0.95, 0.99]) WITHIN GROUP (ORDER BY delay),
    max(delay)
FROM (
    SELECT arrived_at, extract(epoch FROM arrived_at - sent_at)::double precision AS delay
    FROM predictions
    WHERE arrived_at >= %(since)s
) AS latest;

-- name: one_transaction
SELECT
    p.request_id, p.occurred_at, p.score, p.decision, p.model_version, p.card_count_1h,
    p.card_amount_sum_30d, p.distance_to_merchant_km, t.amt, t.category, t.merch_lat, t.merch_long,
    l.revision, l.status, l.known_at
FROM predictions AS p
LEFT JOIN transactions AS t ON t.trans_num = p.transaction_id
LEFT JOIN labels AS l ON l.transaction_id = p.transaction_id
WHERE p.transaction_id = %(transaction)s
ORDER BY p.request_id, l.revision;

-- name: latest_of_card
SELECT occurred_at, transaction_id, score, decision, amt, category
FROM predictions
WHERE card_id = %(card)s
ORDER BY occurred_at DESC, transaction_id
LIMIT 20;

-- name: service_against_batch
SELECT count(*), {differences}
FROM predictions AS p
JOIN batch_features AS b USING (transaction_id, occurred_at)
WHERE p.model_name = %(model)s AND p.model_version = %(version)s
    AND p.occurred_at >= %(start)s AND p.occurred_at < %(end)s
    AND b.occurred_at >= %(start)s AND b.occurred_at < %(end)s;

-- name: sequence_gaps
SELECT producer, process_id, count(*), max(sequence) - min(sequence) + 1 - count(*)
FROM predictions
GROUP BY producer, process_id
ORDER BY producer, process_id;
