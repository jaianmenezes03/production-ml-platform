from collections.abc import Callable
from typing import Literal

import numpy as np
import pandas as pd
import pytest
from leakage import CARD_ID, check_no_leakage, sample_transactions

from fraud_platform.features.geography import build_geography
from fraud_platform.features.schema import (
    IS_FRAUD,
    LATITUDE,
    LONGITUDE,
    MERCHANT_LATITUDE,
    MERCHANT_LONGITUDE,
)

COORDINATES = [LATITUDE, LONGITUDE, MERCHANT_LATITUDE, MERCHANT_LONGITUDE]
DISTANCE = "distance_to_merchant_km"
# Worked out by hand, 6371.0088 km times pi / 180. Every expected distance is a multiple of it.
ONE_DEGREE_KM = 111.1950802335


def points(*rows: tuple[float, float, float, float]) -> pd.DataFrame:
    return pd.DataFrame(rows, columns=COORDINATES, dtype="float64")


# Valid, so that one broken value in the middle is the only reason to refuse them.
VALID = points((40, -75, 41, -75), (30, -90, 30.5, -90.5), (35, -80, 35, -81))


def test_builder_does_not_leak() -> None:
    check_no_leakage(build_geography)


@pytest.mark.parametrize(
    ("row", "degrees"),
    [
        pytest.param((40, -75, 41, -75), 1, id="along a meridian"),
        pytest.param((0, 10, 0, 11), 1, id="along the equator"),
        pytest.param((0, 179.5, 0, -179.5), 1, id="across the 180 meridian going east"),
        pytest.param((0, -179.5, 0, 179.5), 1, id="across the 180 meridian going west"),
        pytest.param((60, 0, 60, 180), 60, id="over the pole"),
        # The cosine of the angle is the sine of 45 degrees squared, which is a half.
        pytest.param((45, 0, 45, 90), 60, id="both axes change"),
        pytest.param((0, 0, 45, 90), 90, id="quarter of the globe"),
        pytest.param((0, 0, 0, 180), 180, id="antipodes on the equator"),
        pytest.param((90, 0, -90, 0), 180, id="from pole to pole"),
        pytest.param((30.7, 40.3, -30.7, -139.7), 180, id="antipodes elsewhere"),
        pytest.param((10, 20, 10.000001, 20), 0.000001, id="eleven centimetres"),
    ],
)
def test_known_distances(row: tuple[float, float, float, float], degrees: float) -> None:
    distance = build_geography(points(row))[DISTANCE]
    assert distance.tolist() == pytest.approx([degrees * ONE_DEGREE_KM], rel=1e-8, abs=0)


def test_almost_antipodes_are_not_rounded_to_antipodes() -> None:
    # Eleven centimetres short of half the globe, too little for a tolerance on the whole distance.
    distance = build_geography(points((0, 0, 0, 179.999999)))[DISTANCE]
    shortfall = 180 * ONE_DEGREE_KM - distance
    assert shortfall.tolist() == pytest.approx([0.000001 * ONE_DEGREE_KM], rel=1e-3, abs=0)


def test_the_same_point_is_at_no_distance() -> None:
    places = np.random.default_rng(1).uniform((-90, -180), (90, 180), size=(5000, 2))
    same = pd.DataFrame(np.hstack([places, places]), columns=COORDINATES)
    assert (build_geography(same)[DISTANCE] == 0).all()


def test_two_names_of_the_same_meridian_are_the_same_place() -> None:
    # Pi is rounded, so a full turn ends a few nanometres away. This allows a micrometre.
    distance = build_geography(points((10, 180, 10, -180)))[DISTANCE]
    assert distance.tolist() == pytest.approx([0], abs=1e-9)


def test_antipodes_are_never_missing() -> None:
    places = np.random.default_rng(2).uniform((-90, -180), (90, 0), size=(5000, 2))
    opposite = places * (-1, 1) + (0, 180)
    distance = build_geography(pd.DataFrame(np.hstack([places, opposite]), columns=COORDINATES))
    np.testing.assert_allclose(distance[DISTANCE], 180 * ONE_DEGREE_KM, rtol=1e-8)


def test_only_the_distance_is_returned_and_only_coordinates_are_needed() -> None:
    transactions = sample_transactions()
    features = build_geography(transactions)
    assert list(features) == [DISTANCE]
    assert features[DISTANCE].dtype == "float64"
    unlabelled = transactions.drop(columns=[IS_FRAUD, CARD_ID])
    pd.testing.assert_frame_equal(build_geography(unlabelled), features, check_exact=True)
    pd.testing.assert_frame_equal(
        build_geography(transactions[COORDINATES]), features, check_exact=True
    )


@pytest.mark.parametrize("dtype", ["float32", "Float32", "Float64"])
def test_the_number_type_does_not_change_the_result(
    dtype: Literal["float32", "Float32", "Float64"],
) -> None:
    # Values that exist in float32, but whose sines do not.
    double = points((40.1, -75.3, 40.7, -74.9), (30.3, -90.7, 30.9, -91.1)).astype("float32")
    pd.testing.assert_frame_equal(
        build_geography(double.astype(dtype)),
        build_geography(double.astype("float64")),
        check_exact=True,
    )


def test_whole_degrees_can_be_integers() -> None:
    whole = points((40, -75, 41, -75))
    pd.testing.assert_frame_equal(
        build_geography(whole.astype("int64")), build_geography(whole), check_exact=True
    )


def test_repeated_index_labels_are_kept() -> None:
    # Each split starts from zero, so joining two of them repeats every label.
    joined = pd.concat([points((0, 0, 1, 0)), points((0, 0, 2, 0))])
    features = build_geography(joined)
    assert features.index.tolist() == [0, 0]
    assert features[DISTANCE].tolist() == pytest.approx([ONE_DEGREE_KM, 2 * ONE_DEGREE_KM])


def test_no_transactions_give_no_features() -> None:
    features = build_geography(sample_transactions().iloc[:0])
    assert features.shape == (0, 1)
    assert features[DISTANCE].dtype == "float64"


@pytest.mark.parametrize(
    "row", [(90, 180, -90, -180), (-90, -180, 90, 180)], ids=["highest", "lowest"]
)
def test_the_limits_are_valid(row: tuple[float, float, float, float]) -> None:
    assert build_geography(points(row))[DISTANCE].notna().all()


@pytest.mark.parametrize("name", COORDINATES)
@pytest.mark.parametrize(
    "bad", [np.nan, np.inf, -np.inf, 180.0625, -180.0625], ids=["nan", "inf", "-inf", "high", "low"]
)
def test_bad_coordinates_are_refused(name: str, bad: float) -> None:
    broken = VALID.copy()
    broken.loc[1, name] = bad
    with pytest.raises(ValueError, match=f"^{name} must be present, finite and within") as error:
        build_geography(broken)
    assert "0625" not in str(error.value)


@pytest.mark.parametrize("name", [LATITUDE, MERCHANT_LATITUDE])
@pytest.mark.parametrize("bad", [90.0625, -90.0625])
def test_latitude_stops_at_the_poles(name: str, bad: float) -> None:
    broken = VALID.copy()
    broken.loc[1, name] = bad
    with pytest.raises(ValueError, match=f"^{name} must be present, finite and within 90 degrees$"):
        build_geography(broken)


def test_a_nullable_column_with_a_missing_value_is_refused() -> None:
    broken = VALID.astype("Float64")
    broken.loc[1, LATITUDE] = pd.NA
    with pytest.raises(ValueError, match=f"^{LATITUDE} must be present"):
        build_geography(broken)


@pytest.mark.parametrize("name", COORDINATES)
@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (lambda frame, name: frame.drop(columns=name), "must be exactly one column$"),
        (lambda frame, name: pd.concat([frame, frame[[name]]], axis=1), "must be exactly one"),
        (lambda frame, name: frame.astype({name: "str"}), "must be a column of numbers$"),
        (lambda frame, name: frame.astype({name: "object"}), "must be a column of numbers$"),
        (lambda frame, name: frame.assign(**{name: True}), "must be a column of numbers$"),
    ],
    ids=["missing", "repeated", "text", "objects", "booleans"],
)
def test_wrong_columns_are_refused(
    name: str, change: Callable[[pd.DataFrame, str], pd.DataFrame], problem: str
) -> None:
    with pytest.raises(ValueError, match=f"^{name} {problem}"):
        build_geography(change(VALID, name))
