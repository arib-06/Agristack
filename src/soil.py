"""Dynamic SoilGrids WCS ingestion for Agristack locations."""
from __future__ import annotations

import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping

import pandas as pd
import requests

BASE_DIR = Path(__file__).resolve().parent.parent
SOIL_DIR = BASE_DIR / "data" / "raw" / "soil"
SOIL_DIR.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(BASE_DIR))

from config.analysis import LOCATIONS
from config.soil import (
    SOIL_CSV_NAME, SOIL_DEPTHS, SOILGRIDS_BASE_URL, SOILGRIDS_SOURCE,
    SOILGRIDS_VERSION, SOIL_OUTPUT_CRS_URI, SOIL_PROPERTIES, SOIL_QUANTILE,
    SOIL_REQUEST_FORMAT, SOIL_SCALING, SOIL_SUBSETTING_CRS,
    SOIL_SUBSETTING_CRS_URI, SOIL_TIMEOUT_SECONDS, SOIL_WINDOW_METRES,
)


class SoilGridsError(RuntimeError):
    """A contextual SoilGrids extraction failure."""


def coverage_id(property_name: str, depth: str, prediction_layer: str = SOIL_QUANTILE) -> str:
    if property_name not in SOIL_SCALING:
        raise ValueError(f"Unsupported SoilGrids property: {property_name}")
    if depth not in SOIL_DEPTHS:
        raise ValueError(f"Unsupported SoilGrids depth: {depth}")
    return f"{property_name}_{depth}_{prediction_layer}"


def _native_crs():
    try:
        from pyproj import CRS
        try:
            return CRS.from_user_input(SOIL_SUBSETTING_CRS)
        except Exception:
            return CRS.from_proj4("+proj=igh +datum=WGS84 +units=m +no_defs")
    except ImportError as exc:
        raise SoilGridsError("pyproj is required for SoilGrids CRS transformation") from exc


def location_to_bounds(latitude: float, longitude: float, window_metres: float = SOIL_WINDOW_METRES) -> tuple[float, float, float, float]:
    """Return a centred square in native SoilGrids X/Y coordinates."""
    if not (-90 <= float(latitude) <= 90 and -180 <= float(longitude) <= 180):
        raise ValueError(f"Invalid latitude/longitude: {latitude}, {longitude}")
    try:
        from pyproj import Transformer
        transformer = Transformer.from_crs("EPSG:4326", _native_crs(), always_xy=True)
        x, y = transformer.transform(float(longitude), float(latitude))
    except ImportError as exc:
        raise SoilGridsError("pyproj is required for SoilGrids CRS transformation") from exc
    half = float(window_metres) / 2.0
    return x - half, x + half, y - half, y + half


def build_wcs_params(request: str, coverage: str | None = None, bounds: tuple[float, float, float, float] | None = None) -> list[tuple[str, str]]:
    params: list[tuple[str, str]] = [("SERVICE", "WCS"), ("VERSION", SOILGRIDS_VERSION), ("REQUEST", request)]
    if coverage:
        params.append(("COVERAGEID", coverage))
    if bounds:
        xmin, xmax, ymin, ymax = bounds
        params.extend([
            ("FORMAT", SOIL_REQUEST_FORMAT), ("SUBSET", f"X({xmin:.6f},{xmax:.6f})"),
            ("SUBSET", f"Y({ymin:.6f},{ymax:.6f})"),
            ("SUBSETTINGCRS", SOIL_SUBSETTING_CRS_URI), ("OUTPUTCRS", SOIL_OUTPUT_CRS_URI),
        ])
    return params


def _request(session: requests.Session, property_name: str, depth: str, request: str, coverage: str | None = None, bounds=None) -> requests.Response:
    try:
        response = session.get(SOILGRIDS_BASE_URL, params=[("map", f"/map/{property_name}.map"), *build_wcs_params(request, coverage, bounds)], timeout=SOIL_TIMEOUT_SECONDS)
        response.raise_for_status()
    except requests.RequestException as exc:
        raise SoilGridsError(f"WCS {request} failed for {coverage or property_name}: {exc}") from exc
    return response


def _xml_ids(content: bytes) -> set[str]:
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise SoilGridsError("SoilGrids returned malformed XML") from exc
    ids = set()
    for elem in root.iter():
        if elem.tag.rsplit("}", 1)[-1].lower() in {"coverageid", "identifier"} and elem.text:
            ids.add(elem.text.strip())
    return ids


def validate_coverage(session: requests.Session, property_name: str, depth: str, prediction_layer: str) -> str:
    coverage = coverage_id(property_name, depth, prediction_layer)
    available = _xml_ids(_request(session, property_name, depth, "GetCapabilities").content)
    if available and coverage not in available:
        raise SoilGridsError(f"Coverage {coverage} is not advertised by {property_name}.map")
    described = _xml_ids(_request(session, property_name, depth, "DescribeCoverage", coverage).content)
    if described and coverage not in described:
        raise SoilGridsError(f"DescribeCoverage did not return {coverage}")
    return coverage


def _extract_value(content: bytes, latitude: float, longitude: float, coverage: str) -> tuple[float | None, dict[str, Any]]:
    try:
        import numpy as np
        import rasterio
        from rasterio.io import MemoryFile
        from pyproj import Transformer
    except ImportError as exc:
        raise SoilGridsError("rasterio, pyproj, and numpy are required to read GeoTIFFs") from exc
    if not content.startswith((b"II*", b"MM\x00*")):
        raise SoilGridsError(f"GetCoverage for {coverage} did not return a GeoTIFF")
    try:
        with MemoryFile(content) as mem, mem.open() as raster:
            if raster.count < 1 or raster.width < 1 or raster.height < 1:
                raise SoilGridsError(f"Invalid/empty raster for {coverage}")
            # Some current MapServer responses omit the GeoTIFF CRS tag when
            # OUTPUTCRS is the SoilGrids pseudo-EPSG code. WCS still declares
            # the requested output CRS, so use that contract as a safe
            # fallback; a real CRS tag always takes precedence.
            target_crs = raster.crs or _native_crs()
            transformer = Transformer.from_crs("EPSG:4326", target_crs, always_xy=True)
            x, y = transformer.transform(longitude, latitude)
            row, col = raster.index(x, y)
            if not (0 <= row < raster.height and 0 <= col < raster.width):
                raise SoilGridsError(f"Requested coordinate is outside raster for {coverage}")
            raw = raster.read(1, window=((row, row + 1), (col, col + 1)))[0, 0]
            nodata = raster.nodata
            is_nodata = (nodata is not None and raw == nodata) or bool(np.ma.is_masked(raw)) or bool(np.isnan(raw))
            resolution_x = abs(raster.transform.a)
            resolution_y = abs(raster.transform.e)
            if abs(resolution_x - 250.0) > 25 or abs(resolution_y - 250.0) > 25:
                raise SoilGridsError(f"Unexpected raster resolution for {coverage}: {resolution_x} x {resolution_y}")
            return (None if is_nodata else float(raw)), {
                "raster_crs": raster.crs.to_string() if raster.crs else SOIL_SUBSETTING_CRS,
                "resolution_x": resolution_x, "resolution_y": resolution_y,
                "nodata": nodata,
                "row": row, "column": col,
            }
    except SoilGridsError:
        raise
    except Exception as exc:
        raise SoilGridsError(f"Invalid GeoTIFF for {coverage}: {exc}") from exc


def fetch_soil_for_location(location: Mapping[str, Any], *, properties: Iterable[str] = SOIL_PROPERTIES, depths: Iterable[str] = SOIL_DEPTHS, prediction_layer: str = SOIL_QUANTILE, session: requests.Session | None = None) -> pd.DataFrame:
    name, latitude, longitude = str(location["name"]), float(location["latitude"]), float(location["longitude"])
    bounds = location_to_bounds(latitude, longitude)
    http = session or requests.Session()
    rows = []
    for property_name in properties:
        factor, unit = SOIL_SCALING[property_name]
        for depth in depths:
            coverage = validate_coverage(http, property_name, depth, prediction_layer)
            response = _request(http, property_name, depth, "GetCoverage", coverage, bounds)
            raw, meta = _extract_value(response.content, latitude, longitude, coverage)
            rows.append({
                "location": name, "latitude": latitude, "longitude": longitude,
                "property": property_name, "depth": depth, "prediction_layer": prediction_layer,
                "raw_value": raw, "value": None if raw is None else raw / factor,
                "unit": unit, "source": SOILGRIDS_SOURCE,
                "retrieved_at": datetime.now(timezone.utc).isoformat(), **meta,
            })
    return pd.DataFrame(rows)


def validate_soil_dataframe(df: pd.DataFrame, expected_locations: Iterable[Mapping[str, Any]] = LOCATIONS) -> None:
    required = {"location", "latitude", "longitude", "property", "depth", "prediction_layer", "raw_value", "value", "unit", "source", "retrieved_at"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"SoilGrids CSV missing columns: {sorted(missing)}")
    key = ["location", "property", "depth", "prediction_layer"]
    if df.duplicated(key).any():
        raise ValueError("Duplicate SoilGrids logical records found")
    configured = {str(loc["name"]) for loc in expected_locations}
    unexpected = set(df["location"].dropna()) - configured
    if unexpected:
        raise ValueError(f"SoilGrids contains locations not in configuration: {unexpected}")


def ingest(locations: Iterable[Mapping[str, Any]] = LOCATIONS) -> Path:
    print("Starting SoilGrids ingestion")
    frames = []
    for location in locations:
        print(f"Location: {location['name']} ({location['latitude']}, {location['longitude']})")
        frames.append(fetch_soil_for_location(location))
    if not frames:
        raise RuntimeError("No SoilGrids locations configured")
    result = pd.concat(frames, ignore_index=True)
    validate_soil_dataframe(result, locations)
    output = SOIL_DIR / SOIL_CSV_NAME
    try:
        result.to_csv(output, index=False)
    except OSError as exc:
        raise SoilGridsError(f"Could not write SoilGrids CSV {output}: {exc}") from exc
    print(f"Saved {len(result)} SoilGrids rows to {output}")
    return output


if __name__ == "__main__":
    ingest()
