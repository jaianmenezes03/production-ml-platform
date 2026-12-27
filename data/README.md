# Data

Datasets are stored here locally and never committed. `uv run poe data` downloads and verifies them.

- **Source:** [Credit Card Transactions Fraud Detection](https://www.kaggle.com/datasets/kartik2112/fraud-detection),
  simulated with the [Sparkov generator](https://github.com/namebrandon/Sparkov_Data_Generation)
- **License shown by Kaggle:** CC0, public domain
- **Size:** 1,852,394 transactions, 9,651 frauds, 999 cards, 693 merchants, January 2019 to December 2020
- **Checksums:** pinned in `src/fraud_platform/ingestion/download.py`

## Known limitations

The data is simulated. Results show that the platform works, not how well it would catch real fraud.

- 91 cards contain only fraudulent transactions, so an empty legitimate history reveals the label
- Fraud on each card is a single episode of at most 70 hours, so past confirmed fraud says little
- Fraud concentrates from 22:00 to 03:59 and never exceeds 1,376.04, which makes it easier to detect
- Every merchant name starts with `fraud_`, a generator prefix with no meaning
- `unix_time` is about seven years behind `trans_date_trans_time`, which is the clock used here
- `fraudTrain.csv` is not sorted by time, and 32,843 rows share a timestamp with an earlier row
- Names, addresses and birth dates are fictional, but are still treated as personal data
