import pandas as pd
import pytest

from config.soil import SOIL_SCALING
from src.soil import build_wcs_params, coverage_id, location_to_bounds, validate_soil_dataframe


def test_coverage_id_and_request():
    assert coverage_id("nitrogen", "5-15cm") == "nitrogen_5-15cm_Q0.5"
    params = build_wcs_params("GetCoverage", "nitrogen_5-15cm_Q0.5", (1, 2, 3, 4))
    assert ("COVERAGEID", "nitrogen_5-15cm_Q0.5") in params
    assert ("SUBSET", "X(1.000000,2.000000)") in params
    assert ("SUBSET", "Y(3.000000,4.000000)") in params


def test_bounds_change_with_location():
    first = location_to_bounds(30.9010, 75.8573)
    second = location_to_bounds(31.0000, 76.0000)
    assert first != second


def test_scaling_factors_are_property_specific():
    assert 100 / SOIL_SCALING["nitrogen"][0] == 1
    assert 100 / SOIL_SCALING["soc"][0] == 10
    assert SOIL_SCALING["bdod"][0] != SOIL_SCALING["clay"][0]


def test_csv_schema_and_duplicate_validation():
    row = {"location": "Ludhiana", "latitude": 30.901, "longitude": 75.8573,
           "property": "phh2o", "depth": "0-5cm", "prediction_layer": "Q0.5",
           "raw_value": 70, "value": 7, "unit": "pH", "source": "SoilGrids 2.0",
           "retrieved_at": "2026-01-01T00:00:00+00:00"}
    validate_soil_dataframe(pd.DataFrame([row]))
    with pytest.raises(ValueError, match="Duplicate"):
        validate_soil_dataframe(pd.DataFrame([row, row]))
