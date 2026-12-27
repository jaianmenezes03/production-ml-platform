# Model card

Final report of [Phase 1](plans/phase-1.md). The model scores card transactions for fraud, and two
thresholds turn the score into approve, review or decline.

Everything was trained and measured on the full Sparkov dataset, which is simulated. Nothing here says how
well the model would catch fraud at a real company, and it must not be used to decide on real transactions.

## Final results

XGBoost was selected because it had the lowest cost on validation. The model, its calibration and its
thresholds were fixed before the test split was opened, once, on 2026-12-27.

| Measure | Validation | Test |
| --- | ---: | ---: |
| Period | 2020-06-21 to 2020-10-03 | 2020-10-03 to 2020-12-31 |
| Transactions | 277,859 | 277,860 |
| Frauds | 1,221 | 924 |
| PR-AUC | 0.959 (0.945 to 0.969) | 0.959 (0.942 to 0.972) |
| ROC-AUC | 0.9991 (0.9982 to 0.9997) | 0.9987 (0.9971 to 0.9997) |
| Brier score | 0.00064 (0.00052 to 0.00077) | 0.00046 (0.00037 to 0.00058) |
| Simulated cost | 15,059 | 12,628 |
| Cost of approving everything | 649,979 | 483,346 |
| Good transactions declined | 227 | 186 |
| Transactions sent to review | 1,511 | 1,359 |

- Intervals are 95%, resampled by card. The costs have no interval
- PR-AUC did not drop on test. A model that knows nothing would get about 0.003, the share of fraud there
- The cost on test is 97.4% below approving everything, against 97.7% on validation. The total is lower
  partly because test has fewer frauds, so it does not mean that the model got better
- The test cost is 5,761 of missed fraud, 2,790 of declined good transactions and 4,077 of reviews
- The logistic regression costs 86,463 on validation, with a PR-AUC of 0.667. It was not selected, so it was
  not measured on test

## Cost assumptions

The costs are simulated premises, approved in [ADR-004](adr/004-decision-thresholds-and-costs.md). They are not
real market costs. A missed fraud loses its full amount, a review costs 3 and catches 80% of the frauds, and
declining a good transaction costs 15.

Each line changes one premise. Its thresholds were chosen on validation and applied to test unchanged.

| Scenario | Validation cost | Test cost | Test false declines | Test reviews |
| --- | ---: | ---: | ---: | ---: |
| Baseline | 15,059 | 12,628 | 186 | 1,359 |
| Missed fraud loses 50% | 10,735 | 8,469 | 186 | 639 |
| Missed fraud loses 75% | 13,198 | 10,575 | 186 | 1,112 |
| Review costs 1 | 11,451 | 9,840 | 186 | 1,982 |
| Review costs 5 | 17,335 | 13,508 | 186 | 639 |
| Review costs 10 | 20,542 | 14,924 | 603 | 190 |
| Declined good transaction costs 5 | 10,939 | 8,251 | 788 | 720 |
| Declined good transaction costs 30 | 18,464 | 15,418 | 186 | 1,359 |
| Declined good transaction costs 50 | 21,330 | 16,984 | 65 | 1,519 |
| Review catches 60% | 18,843 | 16,067 | 186 | 1,112 |
| Review catches 95% | 11,836 | 9,109 | 65 | 1,519 |

The test cost goes from 8,251 to 16,984. The cost of declining a good transaction moves it the most, over the
values tried.

## Limitations

- **Simulated data.** Fraud follows the rules of a generator. The study below shows how much the models depend
  on amount, card history and hour
- **Similar periods.** Test comes right after validation and from the same simulator. A stable result here does
  not show that the model resists new kinds of fraud
- **Simple costs.** Reviewers never block a good customer, and have no delay or limit. Declining a fraud is free.
  Both make the cost look lower than it would be
- **One premise at a time.** The scenarios do not show how two premises act together
- **Test was used.** Any later choice based on these numbers needs new data to be measured fairly

## Reproduce

The commands are in [contributing](../CONTRIBUTING.md#experiment-tracking). The official run used a new clone of
commit `c4bc769`. In that clone, splitting the raw files again gave the same checksums. The validation metrics of
both models, 143 each, are equal to the ones from the earlier official runs.

| Model | Run in MLflow | Measured on |
| --- | --- | --- |
| XGBoost | `fcebf683` | Validation and test |
| Logistic regression | `6b341c61` | Validation |

## Champion

The model in use is version 1 of `fraud-model`, promoted on 2026-12-27 by the rules of
[ADR-012](adr/012-model-promotion.md). Both attempts below ran on the real MLflow store, from commit `17a4e0b`.
The models were scored on validation only, with the same simulated costs, and the test file was not opened.

| Candidate | Version | Result | Attempt in `fraud-promotion` |
| --- | ---: | --- | --- |
| XGBoost `fcebf683` | 1 | Passed every gate and became the champion | `26c4678e` |
| Logistic regression `6b341c61` | 2 | Blocked, the champion did not change | `e3c297fe` |

The logistic regression passed the origin and integrity gates, and was blocked by the other three:

| Gate | Value | Limit |
| --- | ---: | ---: |
| Cost as a share of approving everything | 13.3% | 10% |
| Cost | 86,463 | 15,059, the cost of the champion |
| Upper end of the 95% interval of the difference, as a share of the champion cost | 553% | 5% |

- The first champion had nothing to be compared with, so only the origin, integrity and usefulness gates judged it
- The difference is 474%, from 397% to 553%. That uses the seed of `configs/promotion.yaml`. Seed 0
  gives the 401% to 555% of ADR-012
- The champion comes from commit `c4bc769`. Its commit and data checksums are the ones saved in its run

[Contributing](../CONTRIBUTING.md#model-promotion) has the commands.

## Simulator artifacts

The simulator may give shortcuts that do not exist outside of it. Both models were trained again without
each one, with the same settings, periods and seed.

- PR-AUC and cost come from the validation split. This study did not open the test split
- The interval is 95%, resampled by card
- The cost uses the simulated premises of [ADR-004](adr/004-decision-thresholds-and-costs.md), with
  thresholds chosen again for each variant on these same rows. Approving everything on all cards costs 649,979
- A model that knows nothing gets a PR-AUC of about 0.004, the share of fraud in validation

### All validation cards

| Variant | XGBoost PR-AUC | XGBoost cost | Logistic regression PR-AUC | Logistic regression cost |
| --- | ---: | ---: | ---: | ---: |
| Complete | 0.959 (0.945 to 0.969) | 15,059 | 0.667 (0.619 to 0.711) | 86,463 |
| Trained without the cards with only fraud | 0.953 (0.939 to 0.964) | 16,993 | 0.662 (0.615 to 0.704) | 88,395 |
| Without the 30 day count | 0.958 (0.943 to 0.968) | 15,397 | 0.668 (0.618 to 0.710) | 87,623 |
| Without the whole card history | 0.782 (0.748 to 0.819) | 39,895 | 0.380 (0.330 to 0.435) | 97,541 |
| Without the hour | 0.925 (0.908 to 0.941) | 25,793 | 0.606 (0.555 to 0.659) | 95,230 |
| Without the amount | 0.729 (0.687 to 0.769) | 99,570 | 0.564 (0.501 to 0.620) | 148,620 |
| Without hour and amount | 0.603 (0.553 to 0.657) | 146,915 | 0.456 (0.388 to 0.517) | 167,391 |
| Without all of them | 0.010 (0.008 to 0.012) | 434,098 | 0.010 (0.008 to 0.013) | 424,497 |

### Without the validation cards that contain only fraud

| Variant | XGBoost PR-AUC | XGBoost cost | Logistic regression PR-AUC | Logistic regression cost |
| --- | ---: | ---: | ---: | ---: |
| Complete | 0.954 (0.938 to 0.965) | 14,957 | 0.634 (0.586 to 0.681) | 85,181 |
| Trained without the cards with only fraud | 0.951 (0.935 to 0.963) | 15,777 | 0.636 (0.587 to 0.681) | 84,310 |
| Without the 30 day count | 0.952 (0.934 to 0.964) | 15,289 | 0.634 (0.586 to 0.680) | 86,341 |
| Without the whole card history | 0.767 (0.728 to 0.803) | 38,803 | 0.352 (0.299 to 0.401) | 91,392 |
| Without the hour | 0.916 (0.891 to 0.934) | 25,629 | 0.565 (0.509 to 0.618) | 93,876 |
| Without the amount | 0.701 (0.657 to 0.739) | 98,485 | 0.514 (0.465 to 0.566) | 145,475 |
| Without hour and amount | 0.560 (0.503 to 0.608) | 145,902 | 0.390 (0.334 to 0.448) | 163,842 |
| Without all of them | 0.009 (0.007 to 0.011) | 412,227 | 0.009 (0.008 to 0.011) | 405,666 |

### What each one explains

- **Cards with only fraud.** Little. XGBoost goes from 0.959 to 0.953 when it does not learn from them.
  Measured only on the other cards, it goes from 0.954 to 0.951
- **30 day count.** Almost nothing on its own, 0.959 to 0.958. The other windows probably carry the same
  signal, because removing the whole history has a large effect
- **Hour.** Moderate for XGBoost, 0.959 to 0.925, and its cost goes up by 71%. The simulator puts most fraud
  between 22:00 and 03:59
- **Card history.** Large. XGBoost falls to 0.782 and costs 2.6 times as much
- **Amount.** The largest single effect on XGBoost. It falls to 0.729 and costs 6.6 times as much
- **Hour and amount together.** XGBoost falls to 0.603 and costs 9.8 times as much
- **All of them.** Both models end at 0.010, close to knowing nothing. Category and distance alone are
  not enough

XGBoost beats the logistic regression in every variant except the last one, where neither is useful. The
order of the two models does not depend on a single artifact, but the size of the gap does.

### Limits of this study

- Amount and card history also help against real fraud. The study shows how much the models depend on them,
  not which part of that is artificial
- 86 of the 91 cards with only fraud are visible here. The other five only have transactions in the test split
- The intervals describe each variant alone. Small differences, such as 0.959 against 0.958, are not evidence
  of an effect

### Runs of this study

Official runs in MLflow, from commit `638ee4f`. Each one has its features, thresholds and model.

| Variant | XGBoost | Logistic regression |
| --- | --- | --- |
| Complete | `ee95158d` | `b8c5836d` |
| Trained without the cards with only fraud | `be9eacef` | `d69a3b67` |
| Without the 30 day count | `bfad3b41` | `5644f4cc` |
| Without the whole card history | `958eb651` | `c68e4367` |
| Without the hour | `60585df3` | `026fba74` |
| Without the amount | `c41f122a` | `98e3eb47` |
| Without hour and amount | `2637ee79` | `df46ce5a` |
| Without all of them | `392d673d` | `ddba6ffc` |
