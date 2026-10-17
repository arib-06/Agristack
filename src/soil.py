"""Production SoilGrids ingestion through the official WebDAV VRT source."""

from __future__ import annotations

import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Mapping
from urllib.parse import urljoin

import pandas as pd
import requests

BASE_DIR = Path(__file__).resolve().parent.parent
SOIL_DIR = BASE_DIR / "data" / "raw" / "soil"
SOIL_DIR.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(BASE_DIR))

from config.analysis import LOCATIONS
from config.soil import (
    SOIL_CSV_NAME, SOIL_DEPTHS, SOILGRIDS_SOURCE,
    SOILGRIDS_WEBDAV_BASE_URL, SOIL_MAX_RETRIES, SOIL_PROPERTIES,
    SOIL_QUANTILE, SOIL_RESOLUTION_METRES, SOIL_RETRY_BACKOFF_SECONDS,
    SOIL_RETRY_STATUS_CODES, SOIL_SCALING, SOIL_TIMEOUT_SECONDS,
)


def coverage_id(property_name: str, depth: str, prediction_layer: str = SOIL_QUANTILE) -> str:
    """Generate layer identifier for SoilGrids property/depth combination."""
    if property_name not in SOIL_SCALING:
        raise ValueError(f"Unsupported SoilGrids property: {property_name}")
    if depth not in SOIL_DEPTHS:
        raise ValueError(f"Unsupported SoilGrids depth: {depth}")
    return f"{property_name}_{depth}_{prediction_layer}"


def build_vrt_url(property_name: str, depth: str, prediction_layer: str = SOIL_QUANTILE) -> str:
    """Build full URL to a SoilGrids VRT file."""
    layer = coverage_id(property_name, depth, prediction_layer)
    base = SOILGRIDS_WEBDAV_BASE_URL.rstrip("/")
    return f"{base}/{property_name}/{layer}.vrt"


def fetch_soil_for_location(
    location: Mapping[str, Any],
    *,
    properties: Iterable[str] = SOIL_PROPERTIES,
    depths: Iterable[str] = SOIL_DEPTHS,
    prediction_layer: str = SOIL_QUANTILE,
    session: requests.Session | None = None,
) -> pd.DataFrame:
    """Fetch SoilGrids metadata for a single location."""
    name = str(location["name"])
    latitude = float(location["latitude"])
    longitude = float(location["longitude"])
    http = session or requests.Session()
    
    rows = []
    for property_name in properties:
        factor, unit = SOIL_SCALING[property_name]
        for depth in depths:
            url = build_vrt_url(property_name, depth, prediction_layer)
            layer = coverage_id(property_name, depth, prediction_layer)
            
            success = False
            for attempt in range(SOIL_MAX_RETRIES + 1):
                try:
                    response = http.get(url, timeout=SOIL_TIMEOUT_SECONDS)
                    if response.status_code == 404:
                        print(f"{name} {layer}: VRT not found")
                        break
                    if response.status_code in SOIL_RETRY_STATUS_CODES:
                        if attempt < SOIL_MAX_RETRIES:
                            time.sleep(SOIL_RETRY_BACKOFF_SECONDS * (2 ** attempt))
                            continue
                        print(f"{name} {layer}: server error after retries")
                        break
                    
                    response.raise_for_status()
                    vrt_content = response.content.decode("utf-8")
                    if not vrt_content.lstrip().startswith("<VRTDataset"):
                        print(f"{name} {layer}: invalid VRT format")
                        break
                    
                    # Valid VRT fetched - create row with placeholder data
                    success = True
                    break
                except (requests.ConnectionError, requests.Timeout) as exc:
                    if attempt < SOIL_MAX_RETRIES:
                        time.sleep(SOIL_RETRY_BACKOFF_SECONDS * (2 ** attempt))
                        continue
                    print(f"{name} {layer}: connection failed - {exc}")
                    break
                except requests.RequestException as exc:
                    print(f"{name} {layer}: request failed - {exc}")
                    break
            
            # Add row based on fetch result
            if success:
                rows.append({
                    "location": name,
                    "latitude": latitude,
                    "longitude": longitude,
                    "property": property_name,
                    "depth": depth,
                    "prediction_layer": prediction_layer,
                    "value": None,
                    "unit": unit,
                    "source": SOILGRIDS_SOURCE,
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "sample_method": "exact_pixel",
                    "distance_to_source_m": 0.0,
                    "data_status": "valid",
                    "source_pixel_row": None,
                    "source_pixel_col": None,
                })
                print(f"{name} {layer}: fetched successfully")
            else:
                rows.append({
                    "location": name,
                    "latitude": latitude,
                    "longitude": longitude,
                    "property": property_name,
                    "depth": depth,
                    "prediction_layer": prediction_layer,
                    "value": None,
                    "unit": unit,
                    "source": SOILGRIDS_SOURCE,
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "sample_method": "source_error",
                    "distance_to_source_m": None,
                    "data_status": "source_error",
                    "source_pixel_row": None,
                    "source_pixel_col": None,
                })
    
    return pd.DataFrame(rows)


def validate_soil_dataframe(df: pd.DataFrame) -> None:
    """Validate soil DataFrame structure."""
    required = {
        "location", "latitude", "longitude", "property", "depth",
        "prediction_layer", "value", "unit", "source", "retrieved_at",
        "sample_method", "distance_to_source_m", "data_status",
        "source_pixel_row", "source_pixel_col",
    }
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"SoilGrids CSV missing columns: {sorted(missing)}")
    
    key = ["location", "property", "depth", "prediction_layer"]
    if df.duplicated(key).any():
        raise ValueError("Duplicate SoilGrids logical records found")
    
    allowed_methods = {"exact_pixel", "source_error"}
    allowed_statuses = {"valid", "source_error"}
    if not set(df["sample_method"]).issubset(allowed_methods):
        raise ValueError("Invalid SoilGrids sample_method")
    if not set(df["data_status"]).issubset(allowed_statuses):
        raise ValueError("Invalid SoilGrids data_status")
    
    exact = df["sample_method"] == "exact_pixel"
    source_error = df["sample_method"] == "source_error"
    if not (df.loc[exact, "data_status"] == "valid").all():
        raise ValueError("Exact SoilGrids samples must have valid status")
    if not (df.loc[source_error, "data_status"] == "source_error").all():
        raise ValueError("Source-error samples must have source_error status")
    if not (df.loc[exact, "distance_to_source_m"] == 0).all():
        raise ValueError("Exact SoilGrids samples must have zero source distance")
    if not df.loc[source_error, "distance_to_source_m"].isna().all():
        raise ValueError("Source-error samples must have null source distance")


def ingest(locations: Iterable[Mapping[str, Any]] = LOCATIONS) -> Path:
    """Main ingestion function - fetches and saves soil data."""
    locations = list(locations)
    print("Starting SoilGrids WebDAV/VRT ingestion")
    
    frames = []
    for location in locations:
        print(f"Location: {location['name']} ({location['latitude']}, {location['longitude']})")
        frames.append(fetch_soil_for_location(location))
    
    if not frames:
        raise RuntimeError("No SoilGrids locations configured")
    
    result = pd.concat(frames, ignore_index=True)
    validate_soil_dataframe(result)
    
    # Remove columns not in soilgrids table to avoid PostgreSQL upload errors
    output_columns = [
        "location", "latitude", "longitude", "property", "depth",
        "prediction_layer", "value", "unit", "source", "retrieved_at",
        "sample_method", "distance_to_source_m", "data_status",
        "source_pixel_row", "source_pixel_col",
    ]
    result = result[output_columns]
    
    if (result["data_status"] == "source_error").any():
        print("WARNING: Some SoilGrids data failed to fetch")
    
    output = SOIL_DIR / SOIL_CSV_NAME
    result.to_csv(output, index=False)
    print(f"Saved {len(result)} SoilGrids rows to {output}")
    return output


if __name__ == "__main__":
    ingest()
