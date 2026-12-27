# ADR-004: Decision thresholds and business costs

Status: accepted
Date: 2026-12-26

## Context

The model gives a score, but the business needs a decision: approve, review or decline. Fraud is
under 1% of the transactions, so accuracy says little and a fixed cut at 0.5 has no business reason.
A missed fraud, a manual review and a declined good customer have different costs.

## Options

1. A fixed threshold, or the one with the best F1. Simple, but it ignores money
2. Two score thresholds, review and decline, with the lowest total cost on validation data
3. A decision per transaction from its score and amount. It can cost less, but it needs well
   calibrated scores and is harder to explain and monitor

## Decision

Option 2. Option 3 can be reviewed once calibration was measured on real runs.

| Decision | Fraud | Good transaction |
| --- | --- | --- |
| Approve | amount x loss share | 0 |
| Review | review cost + amount x loss share x (1 - catch share) | review cost |
| Decline | 0 | declined good cost |

- A score equal to a threshold gets the stricter decision
- Every pair of distinct scores is considered, so the result is the exact minimum
- When costs tie, within one part in a billion of the lowest total, the pair that approves more wins, then the one that declines less
- Without fraud everything is approved, and both thresholds are infinite. Empty data is an error
- Thresholds are chosen on validation data only. Test data is used once, to report the cost

The code has no default for the cost values, they are in `configs/training.yaml`. The project owner
approved them on 2026-12-27 as **simulated business premises. They are not real market costs, and do not
come from a source or from data.** They use the currency of the dataset.

| Premise | Baseline | Reasoning |
| --- | --- | --- |
| `missed_fraud_loss_share` | 1.0 | The full amount is lost, nothing is recovered |
| `review_cost` | 3 | A few minutes of an analyst |
| `declined_good_cost` | 15 | Lost margin, support contact and some risk of losing the customer |
| `review_catch_share` | 0.8 | A reviewer still misses one fraud in five |

Two more premises are built into the table of costs:

- **A reviewer never blocks a good customer.** Every good transaction sent to review is approved, so it
  only costs the review. Real reviewers make mistakes, and this makes review look cheaper than it is
- **Declining a fraud costs nothing.** There is no fee, contact or investigation, so blocking looks
  cheaper than it is

### Sensitivity

Each premise changes alone, with the others at the baseline, which gives 11 scenarios.

| Premise | Values |
| --- | --- |
| `missed_fraud_loss_share` | 0.5, 0.75, 1.0 |
| `review_cost` | 1, 3, 5, 10 |
| `declined_good_cost` | 5, 15, 30, 50 |
| `review_catch_share` | 0.6, 0.8, 0.95 |

Every scenario gets its own thresholds, chosen on calibrated validation scores. The report compares total
cost, fraud loss, false declines, reviews and thresholds. Changing one premise at a time shows which one
matters most, but not how two of them act together.

## Consequences

- Any change to a cost value needs a new choice of thresholds
- A review has no delay or capacity limit
- Fees and reputation are left out, so the loss on a missed fraud cannot exceed its amount
- The minimum fits the validation period. Fraud prevalence falls between splits, so the cost on test
  data is expected to differ and must be reported next to it
- The model card must show how the result changes with other cost values

## Evidence

Unit tests compare the search with brute force on 260 small random datasets, 200 of them with
costs of very different sizes. On 280,000 synthetic rows it took under 0.2 seconds on a Ryzen 5
7535HS. The first runs on the full Sparkov dataset are in task 6 of `docs/plans/phase-1.md`.
