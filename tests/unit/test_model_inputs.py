import pandas as pd
from leakage import check_no_leakage, sample_transactions

from fraud_platform.features.behaviour import build_behaviour_features
from fraud_platform.features.calendar import build_calendar
from fraud_platform.features.geography import build_geography
from fraud_platform.features.model_inputs import build_model_inputs


def test_model_inputs_do_not_leak() -> None:
    check_no_leakage(build_model_inputs)


def test_every_feature_is_there_and_nothing_that_identifies_a_row() -> None:
    transactions = sample_transactions()
    inputs = build_model_inputs(transactions)
    features = [build_behaviour_features, build_geography, build_calendar]
    expected = {"amt", "category"}.union(*(builder(transactions) for builder in features))
    assert set(inputs) == expected
    assert not {"card_id", "trans_num", "is_fraud", "merchant"} & set(inputs)
    pd.testing.assert_series_equal(inputs["amt"], transactions["amt"])
