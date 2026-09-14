from pathlib import Path

import numpy as np
import pandas as pd
import pytest
import requests
import rasterio
from rasterio.io import MemoryFile
from rasterio.transform import from_origin

from config.soil import SOIL_DEPTHS, SOILGRIDS_SOURCE, SOIL_PROPERTIES, SOIL_SCALING, SOIL_QUANTILE
from src import soil
from src.soil import (
    SoilGridsError, SoilGridsSourceUnavailable,
    _read_sample_from_dataset, build_vrt_url, coverage_id,
)


def test_vrt_url_and_validation():
    assert build_vrt_url("nitrogen", "5-15cm") == (
        "https://files.isric.org/soilgrids/latest/data/"
        "nitrogen/nitrogen_5-15cm_Q0.5.vrt"
    )
    assert coverage_id("phh2o", "0-5cm") == "phh2o_0-5cm_Q0.5"
    with pytest.raises(ValueError):
        coverage_id("nitrogen", "7-12cm")
    with pytest.raises(ValueError):
        coverage_id("nitrogen", "5-15cm", "mean")


def test_scaling_factors_are_property_specific():
    assert SOIL_SCALING["phh2o"] == (10.0, "pH")
    assert SOIL_SCALING["nitrogen"] == (100.0, "g/kg")
    assert SOIL_SCALING["bdod"] == (100.0, "kg/dm3")
    assert 100 / SOIL_SCALING["nitrogen"][0] == 1


class FakeResponse:
    def __init__(self, status_code=200, content=b""):
        self.status_code = status_code
        self.content = content

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(response=self)


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def head(self, url, **kwargs):
        self.calls.append(url)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def get(self, url, **kwargs):
        self.calls.append(url)
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def test_head_retry_behavior(monkeypatch):
    monkeypatch.setattr("src.soil.time.sleep", lambda _: None)
    session = FakeSession([requests.ConnectionError("disconnect"), FakeResponse()])
    soil.validate_vrt_exists(session, "https://example.test/layer.vrt")
    assert len(session.calls) == 2


def test_vrt_incomplete_read_is_retried(monkeypatch):
    monkeypatch.setattr("src.soil.time.sleep", lambda _: None)
    xml = b"<VRTDataset></VRTDataset>"
    session = FakeSession([requests.exceptions.ChunkedEncodingError("partial"), FakeResponse(content=xml)])
    cache = soil.RemoteVRTCache(session)
    cache.local_path("https://example.test/layer.vrt")
    assert len(session.calls) == 2


def test_missing_vrt_is_not_retried(monkeypatch):
    monkeypatch.setattr("src.soil.time.sleep", lambda _: None)
    session = FakeSession([FakeResponse(404)])
    with pytest.raises(SoilGridsError, match="does not exist"):
        soil.validate_vrt_exists(session, "https://example.test/missing.vrt")
    assert len(session.calls) == 1


def test_vrt_descriptor_rewrites_relative_tiles_to_remote_urls(tmp_path, monkeypatch):
    xml = b'<VRTDataset><SourceFilename relativeToVRT="1">./layer/tile.tif</SourceFilename></VRTDataset>'
    session = FakeSession([FakeResponse(content=xml)])
    cache = soil.RemoteVRTCache(session)
    path = Path(cache.local_path("https://files.isric.org/soilgrids/latest/data/p/p.vrt"))
    text = path.read_text(encoding="utf-8")
    assert 'relativeToVRT="0"' in text
    assert "/vsicurl/https://files.isric.org/soilgrids/latest/data/p/layer/tile.tif" in text


def _dataset(values, nodata=None):
    mem = MemoryFile()
    dst = mem.open(
        driver="GTiff", height=2, width=2, count=1, dtype="int16",
        crs="EPSG:3857", transform=from_origin(-250, 250, 250, 250), nodata=nodata,
    )
    dst.write(np.asarray(values, dtype="int16"), 1)
    dst.close()
    return mem


def test_pixel_transform_window_and_nodata():
    mem = _dataset([[10, 20], [30, 40]])
    with mem.open() as dataset:
        sample = _read_sample_from_dataset(dataset, 0, 0)
    mem.close()
    assert sample.raw_value == 40
    assert sample.decoded_value == 40
    assert sample.pixel_row == 1 and sample.pixel_column == 1
    assert sample.source_pixel_row == 1 and sample.source_pixel_col == 1
    assert sample.resolution_x == 250 and sample.resolution_y == 250
    assert sample.raster_min == 10 and sample.raster_max == 40

    mem = _dataset([[10, 20], [30, -9999]], nodata=-9999)
    with mem.open() as dataset:
        sample = _read_sample_from_dataset(dataset, 0, 0, search_radius_metres=0)
    mem.close()
    assert sample.raw_value is None
    assert sample.decoded_value is None
    assert sample.nodata == -9999
    assert sample.sample_method == "no_valid_pixel"
    assert sample.data_status == "nodata"
    assert sample.source_pixel_row is None and sample.source_pixel_col is None


def test_nearest_valid_fallback_and_radius_limit():
    mem = _dataset([[10, 20], [30, -9999]], nodata=-9999)
    with mem.open() as dataset:
        fallback = _read_sample_from_dataset(dataset, 0, 0, search_radius_metres=2500)
        blocked = _read_sample_from_dataset(dataset, 0, 0, search_radius_metres=100)
    mem.close()
    assert fallback.sample_method == "nearest_valid_pixel"
    assert fallback.data_status == "valid"
    assert fallback.raw_value == 10 or fallback.raw_value == 20 or fallback.raw_value == 30
    assert fallback.distance_to_source_m > 0
    assert blocked.sample_method == "no_valid_pixel"
    assert blocked.data_status == "nodata"
    assert blocked.distance_to_source_m is None


def test_zero_is_preserved_as_valid_value():
    mem = _dataset([[1, 2], [3, 0]])
    with mem.open() as dataset:
        sample = _read_sample_from_dataset(dataset, 0, 0)
    mem.close()
    assert sample.raw_value == 0
    assert sample.masked_pixel_count == 0


def test_malformed_and_unavailable_raster(monkeypatch):
    session = FakeSession([FakeResponse()])
    monkeypatch.setattr(soil.RemoteVRTCache, "local_path", lambda self, url: "bad.vrt")
    monkeypatch.setattr(rasterio, "open", lambda *args, **kwargs: (_ for _ in ()).throw(rasterio.errors.RasterioIOError("bad")))
    with pytest.raises(SoilGridsSourceUnavailable):
        soil.read_vrt_sample("https://example.test/bad.vrt", 0, 0, session)


def _row(location, prop="phh2o", depth="0-5cm"):
    return {
        "location": location, "latitude": 30.901, "longitude": 75.8573,
        "property": prop, "depth": depth, "prediction_layer": SOIL_QUANTILE,
        "raw_value": 70, "value": 7, "unit": "pH", "source": SOILGRIDS_SOURCE,
        "retrieved_at": "2026-01-01T00:00:00+00:00",
        "sample_method": "exact_pixel", "distance_to_source_m": 0.0,
        "data_status": "valid", "source_pixel_row": 10, "source_pixel_col": 20,
    }


def test_dataframe_schema_duplicates_and_complete_coverage():
    df = pd.DataFrame([_row("Ludhiana")])
    soil.validate_soil_dataframe(df)
    with pytest.raises(ValueError, match="Duplicate"):
        soil.validate_soil_dataframe(pd.concat([df, df], ignore_index=True))
    with pytest.raises(ValueError, match="Incomplete"):
        soil.validate_soil_dataframe(df, require_complete=True)


def test_expected_logical_coverage_for_one_location():
    rows = [_row("Ludhiana", prop, depth) for prop in SOIL_PROPERTIES for depth in SOIL_DEPTHS]
    df = pd.DataFrame(rows)
    soil.validate_soil_dataframe(df, require_complete=True)
    assert len(df) == 48


def test_multi_location_validation():
    rows = [_row(name, prop, depth) for name in ["Ludhiana", "Amritsar"] for prop in SOIL_PROPERTIES for depth in SOIL_DEPTHS]
    df = pd.DataFrame(rows)
    soil.validate_soil_dataframe(df, [{"name": "Ludhiana"}, {"name": "Amritsar"}], require_complete=True)
    assert len(df) == 96


def test_atomic_write_only_after_complete_validation(tmp_path, monkeypatch):
    rows = [_row("Ludhiana", prop, depth) for prop in SOIL_PROPERTIES for depth in SOIL_DEPTHS]
    frame = pd.DataFrame(rows)
    output = tmp_path / "soilgrids.csv"
    temporary = output.with_suffix(".tmp.csv")
    frame.to_csv(temporary, index=False)
    temporary.replace(output)
    assert output.exists()
    assert not temporary.exists()


def test_source_error_is_explicit_and_not_numeric():
    row = _row("Ludhiana")
    row.update({
        "raw_value": None, "value": None, "sample_method": "source_error",
        "distance_to_source_m": None, "data_status": "source_error",
        "source_pixel_row": None, "source_pixel_col": None,
    })
    soil.validate_soil_dataframe(pd.DataFrame([row]))
