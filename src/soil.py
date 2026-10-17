"""Production SoilGrids ingestion through the official WebDAV VRT source."""



from __future__ import annotations



import sys

import hashlib

import re

import tempfile

import time

from dataclasses import dataclass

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

    SOILGRIDS_WEBDAV_BASE_URL, SOIL_MAX_RETRIES, SOIL_PIXEL_WINDOW_SIZE,

    SOIL_PROPERTIES, SOIL_QUANTILE, SOIL_RESOLUTION_METRES,

    SOIL_SEARCH_METHOD, SOIL_SEARCH_RADIUS_METRES,

    SOIL_RETRY_BACKOFF_SECONDS, SOIL_RETRY_STATUS_CODES, SOIL_SCALING,

    SOIL_TIMEOUT_SECONDS,

)





class SoilGridsError(RuntimeError):

    """A contextual SoilGrids extraction failure."""





class SoilGridsSourceUnavailable(SoilGridsError):

    """The requested official VRT could not be reached after retries."""





class RemoteVRTCache:

    """Cache small VRT descriptors while retaining remote tile reads."""



    def __init__(self, session: requests.Session) -> None:

        self.session = session

        self.directory = tempfile.TemporaryDirectory(prefix="agr_stack_soilgrids_vrt_")

        self.paths: dict[str, str] = {}



    def _download(self, url: str) -> bytes:

        for attempt in range(SOIL_MAX_RETRIES + 1):

            try:

                response = self.session.get(url, timeout=SOIL_TIMEOUT_SECONDS)

                if response.status_code == 404:

                    raise SoilGridsError(f"SoilGrids VRT does not exist: {url}")

                if response.status_code in SOIL_RETRY_STATUS_CODES and attempt < SOIL_MAX_RETRIES:

                    time.sleep(_retry_delay(attempt))

                    continue

                response.raise_for_status()

                if not response.content.lstrip().startswith(b"<VRTDataset"):

                    raise SoilGridsError(f"Remote SoilGrids source is not a VRT: {url}")

                return response.content

            except requests.HTTPError as exc:

                raise SoilGridsError(f"Invalid response while reading VRT {url}: {exc}") from exc

            except (

                requests.ConnectionError,

                requests.Timeout,

                requests.exceptions.ChunkedEncodingError,

            ) as exc:

                if attempt < SOIL_MAX_RETRIES:

                    time.sleep(_retry_delay(attempt))

                    continue

                raise SoilGridsSourceUnavailable(f"VRT unavailable after retries: {url}: {exc}") from exc

            except requests.RequestException as exc:

                if attempt < SOIL_MAX_RETRIES:

                    time.sleep(_retry_delay(attempt))

                    continue

                raise SoilGridsSourceUnavailable(f"VRT request failed after retries: {url}: {exc}") from exc

        raise SoilGridsSourceUnavailable(f"VRT download failed: {url}")



    def local_path(self, url: str) -> str:

        if url in self.paths:

            return self.paths[url]

        text = self._download(url).decode("utf-8")



        def absolute_source(match: re.Match[str]) -> str:

            relative = match.group(3).strip()

            absolute = urljoin(url, relative)

            return f'{match.group(1)}0{match.group(2)}/vsicurl/{absolute}{match.group(4)}'



        text = re.sub(

            r'(<SourceFilename\s+relativeToVRT=")1("[^>]*>)(.*?)(</SourceFilename>)',

            absolute_source,

            text,

            flags=re.DOTALL,

        )

        path = Path(self.directory.name) / f"{hashlib.sha256(url.encode()).hexdigest()}.vrt"

        path.write_text(text, encoding="utf-8")

        self.paths[url] = str(path)

        return str(path)





@dataclass(frozen=True)

class RasterSample:

    raw_value: float | None

    decoded_value: float | None

    raster_crs: str

    resolution_x: float

    resolution_y: float

    nodata: float | None

    pixel_row: int

    pixel_column: int

    dtype: str

    raster_min: float | None

    raster_max: float | None

    masked_pixel_count: int

    tags: dict[str, str]

    sample_method: str

    data_status: str

    distance_to_source_m: float | None

    source_pixel_row: int | None

    source_pixel_col: int | None





def coverage_id(property_name: str, depth: str, prediction_layer: str = SOIL_QUANTILE) -> str:

    if property_name not in SOIL_SCALING:

        raise ValueError(f"Unsupported SoilGrids property: {property_name}")

    if depth not in SOIL_DEPTHS:

        raise ValueError(f"Unsupported SoilGrids depth: {depth}")

    if prediction_layer != SOIL_QUANTILE:

        raise ValueError(f"Unsupported production prediction layer: {prediction_layer}")

    return f"{property_name}_{depth}_{prediction_layer}"





def build_vrt_url(property_name: str, depth: str, prediction_layer: str = SOIL_QUANTILE) -> str:

    layer = coverage_id(property_name, depth, prediction_layer)

    return urljoin(SOILGRIDS_WEBDAV_BASE_URL.rstrip("/") + "/", f"{property_name}/{layer}.vrt")





def _retry_delay(attempt: int) -> float:

    return SOIL_RETRY_BACKOFF_SECONDS * (2 ** attempt)





def validate_vrt_exists(session: requests.Session, url: str) -> None:

    """Check the remote VRT before asking GDAL to open it."""

    for attempt in range(SOIL_MAX_RETRIES + 1):

        try:

            response = session.head(url, timeout=SOIL_TIMEOUT_SECONDS, allow_redirects=True)

            if response.status_code == 404:

                raise SoilGridsError(f"SoilGrids VRT does not exist: {url}")

            if response.status_code in SOIL_RETRY_STATUS_CODES and attempt < SOIL_MAX_RETRIES:

                time.sleep(_retry_delay(attempt))

                continue

            response.raise_for_status()

            return

        except requests.HTTPError as exc:

            raise SoilGridsError(f"Invalid response while checking SoilGrids VRT {url}: {exc}") from exc

        except (requests.ConnectionError, requests.Timeout) as exc:

            if attempt < SOIL_MAX_RETRIES:

                time.sleep(_retry_delay(attempt))

                continue

            raise SoilGridsSourceUnavailable(f"VRT unavailable after retries: {url}: {exc}") from exc

        except requests.RequestException as exc:

            raise SoilGridsSourceUnavailable(f"VRT request failed: {url}: {exc}") from exc





def _read_sample_from_dataset(

    dataset: Any,

    latitude: float,

    longitude: float,

    search_radius_metres: float = SOIL_SEARCH_RADIUS_METRES,

    search_method: str = SOIL_SEARCH_METHOD,

) -> RasterSample:

    """Extract an exact pixel, or a transparently recorded nearby fallback."""

    import numpy as np

    from pyproj import Transformer

    from rasterio.windows import Window



    if search_method != "nearest_valid_pixel":

        raise ValueError(f"Unsupported SoilGrids search method: {search_method}")

    if search_radius_metres < 0:

        raise ValueError("SoilGrids search radius cannot be negative")

    if dataset.width < 1 or dataset.height < 1 or dataset.crs is None:

        raise SoilGridsError("Remote SoilGrids VRT has invalid dimensions or no CRS")

    if dataset.count < 1:

        raise SoilGridsError("Remote SoilGrids VRT has no raster bands")



    resolution_x, resolution_y = abs(dataset.transform.a), abs(dataset.transform.e)

    if (abs(resolution_x - SOIL_RESOLUTION_METRES) > SOIL_RESOLUTION_METRES * 0.1

            or abs(resolution_y - SOIL_RESOLUTION_METRES) > SOIL_RESOLUTION_METRES * 0.1):

        raise SoilGridsError(f"Unexpected SoilGrids resolution: {resolution_x} x {resolution_y}")



    transformer = Transformer.from_crs("EPSG:4326", dataset.crs, always_xy=True)

    x, y = transformer.transform(float(longitude), float(latitude))

    row, column = dataset.index(x, y)

    if not (0 <= row < dataset.height and 0 <= column < dataset.width):

        raise SoilGridsError("Requested coordinate falls outside the SoilGrids VRT")



    radius_pixels = int(np.ceil(search_radius_metres / min(resolution_x, resolution_y)))

    row_start = max(0, row - radius_pixels)

    col_start = max(0, column - radius_pixels)

    row_stop = min(dataset.height, row + radius_pixels + 1)

    col_stop = min(dataset.width, column + radius_pixels + 1)

    values = dataset.read(

        1,

        window=Window(col_start, row_start, col_stop - col_start, row_stop - row_start),

        masked=True,

    )

    if values.size == 0:

        raise SoilGridsError("SoilGrids VRT returned an empty search window")



    scales = dataset.scales or (1.0,)

    offsets = dataset.offsets or (0.0,)

    scale, offset = float(scales[0]), float(offsets[0])

    valid_mask = ~np.ma.getmaskarray(values)

    valid_mask &= np.isfinite(np.asarray(values, dtype=float))



    candidates: list[tuple[float, int, int, float]] = []

    for local_row, local_col in zip(*np.where(valid_mask)):

        source_row = row_start + int(local_row)

        source_col = col_start + int(local_col)

        center_x, center_y = dataset.transform @ (source_col + 0.5, source_row + 0.5)

        distance = float(np.hypot(center_x - x, center_y - y))

        if distance <= search_radius_metres:

            candidates.append((distance, source_row, source_col, float(values[local_row, local_col])))



    exact_local_row = row - row_start

    exact_local_col = column - col_start

    exact_is_valid = bool(valid_mask[exact_local_row, exact_local_col])

    if exact_is_valid:

        sample_method = "exact_pixel"

        data_status = "valid"

        selected = (0.0, row, column, float(values[exact_local_row, exact_local_col]))

    elif not candidates:

        sample_method = "no_valid_pixel"

        data_status = "nodata"

        selected = None

    else:

        candidates.sort(key=lambda item: item[0])

        distance, source_row, source_col, selected_raw = candidates[0]

        sample_method = "nearest_valid_pixel"

        data_status = "valid"

        selected = (distance, source_row, source_col, selected_raw)



    nodata = dataset.nodata

    unmasked = values.compressed()

    if selected is None:

        selected_distance = None

        selected_row, selected_col = row, column

        source_pixel_row = source_pixel_col = None

        raw = decoded = None

    else:

        selected_distance, selected_row, selected_col, raw = selected

        source_pixel_row, source_pixel_col = selected_row, selected_col

        decoded = raw * scale + offset



    return RasterSample(

        raw_value=raw,

        decoded_value=decoded,

        raster_crs=dataset.crs.to_string(),

        resolution_x=resolution_x,

        resolution_y=resolution_y,

        nodata=nodata,

        pixel_row=selected_row,

        pixel_column=selected_col,

        dtype=str(dataset.dtypes[0]),

        raster_min=None if unmasked.size == 0 else float(unmasked.min()),

        raster_max=None if unmasked.size == 0 else float(unmasked.max()),

        masked_pixel_count=int(np.ma.getmaskarray(values).sum()),

        tags=dataset.tags(),

        sample_method=sample_method,

        data_status=data_status,

        distance_to_source_m=selected_distance,

        source_pixel_row=source_pixel_row,

        source_pixel_col=source_pixel_col,

    )





def read_vrt_sample(

    url: str,

    latitude: float,

    longitude: float,

    session: requests.Session,

    search_radius_metres: float = SOIL_SEARCH_RADIUS_METRES,

    search_method: str = SOIL_SEARCH_METHOD,

    vrt_cache: RemoteVRTCache | None = None,

) -> RasterSample:

    """Read one pixel through a cached VRT descriptor and remote source tiles."""

    import rasterio



    local_vrt = (vrt_cache or RemoteVRTCache(session)).local_path(url)

    last_error: Exception | None = None

    for attempt in range(SOIL_MAX_RETRIES + 1):

        try:

            with rasterio.Env(

                GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",

                CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".vrt,.tif,.ovr",

                GDAL_HTTP_MAX_RETRY=str(SOIL_MAX_RETRIES),

                GDAL_HTTP_RETRY_DELAY=str(SOIL_RETRY_BACKOFF_SECONDS),

            ):

                with rasterio.open(local_vrt) as dataset:

                    return _read_sample_from_dataset(

                        dataset, latitude, longitude, search_radius_metres, search_method

                    )

        except SoilGridsError:

            raise

        except (rasterio.errors.RasterioIOError, OSError) as exc:

            last_error = exc

            if attempt < SOIL_MAX_RETRIES:

                time.sleep(_retry_delay(attempt))

                continue

            raise SoilGridsSourceUnavailable(

                f"Could not read remote SoilGrids VRT after retries: {url}: {exc}"

            ) from exc

    raise SoilGridsSourceUnavailable(f"Could not read remote SoilGrids VRT: {url}: {last_error}")





def fetch_soil_for_location(

    location: Mapping[str, Any], *,

    properties: Iterable[str] = SOIL_PROPERTIES,

    depths: Iterable[str] = SOIL_DEPTHS,

    prediction_layer: str = SOIL_QUANTILE,

    session: requests.Session | None = None,

) -> pd.DataFrame:

    name = str(location["name"])

    latitude = float(location["latitude"])

    longitude = float(location["longitude"])

    http = session or requests.Session()

    vrt_cache = RemoteVRTCache(http)

    rows: list[dict[str, Any]] = []



    for property_name in properties:

        factor, unit = SOIL_SCALING[property_name]

        for depth in depths:

            layer = coverage_id(property_name, depth, prediction_layer)

            url = build_vrt_url(property_name, depth, prediction_layer)

            try:

                sample = read_vrt_sample(url, latitude, longitude, http, vrt_cache=vrt_cache)

            except SoilGridsSourceUnavailable as exc:

                rows.append({

                    "location": name,

                    "latitude": latitude,

                    "longitude": longitude,

                    "property": property_name,

                    "depth": depth,

                    "prediction_layer": prediction_layer,

                    "raw_value": None,

                    "value": None,

                    "unit": unit,

                    "source": SOILGRIDS_SOURCE,

                    "retrieved_at": datetime.now(timezone.utc).isoformat(),

                    "sample_method": "source_error",

                    "distance_to_source_m": None,

                    "data_status": "source_error",

                    "source_pixel_row": None,

                    "source_pixel_col": None,

                    "raster_crs": None,

                    "resolution_x": None,

                    "resolution_y": None,

                    "nodata": None,

                })

                print(f"{name} {layer}: source_error={exc}")

                continue

            rows.append({

                "location": name,

                "latitude": latitude,

                "longitude": longitude,

                "property": property_name,

                "depth": depth,

                "prediction_layer": prediction_layer,

                "raw_value": sample.raw_value,

                "value": None if sample.decoded_value is None else sample.decoded_value / factor,

                "unit": unit,

                "source": SOILGRIDS_SOURCE,

                "retrieved_at": datetime.now(timezone.utc).isoformat(),

                "sample_method": sample.sample_method,

                "distance_to_source_m": sample.distance_to_source_m,

                "data_status": sample.data_status,

                "source_pixel_row": sample.source_pixel_row,

                "source_pixel_col": sample.source_pixel_col,

                "raster_crs": sample.raster_crs,

                "resolution_x": sample.resolution_x,

                "resolution_y": sample.resolution_y,

                "nodata": sample.nodata,

            })

            print(

                f"{name} {layer}: raw={sample.raw_value}, value={rows[-1]['value']} "

                f"{unit}, pixel=({sample.pixel_row},{sample.pixel_column}), "

                f"method={sample.sample_method}, distance={sample.distance_to_source_m}, "

                f"status={sample.data_status}, crs={sample.raster_crs}, "

                f"resolution={sample.resolution_x}m"

            )

    return pd.DataFrame(rows)





def validate_soil_dataframe(

    df: pd.DataFrame,

    expected_locations: Iterable[Mapping[str, Any]] = LOCATIONS,

    *,

    require_complete: bool = False,

) -> None:

    required = {

        "location", "latitude", "longitude", "property", "depth",

        "prediction_layer", "raw_value", "value", "unit", "source", "retrieved_at",

        "sample_method", "distance_to_source_m", "data_status",

        "source_pixel_row", "source_pixel_col",

    }

    missing = required - set(df.columns)

    if missing:

        raise ValueError(f"SoilGrids CSV missing columns: {sorted(missing)}")

    key = ["location", "property", "depth", "prediction_layer"]

    if df.duplicated(key).any():

        raise ValueError("Duplicate SoilGrids logical records found")

    allowed_methods = {"exact_pixel", "nearest_valid_pixel", "no_valid_pixel", "source_error"}

    allowed_statuses = {"valid", "nodata", "source_error"}

    if not set(df["sample_method"]).issubset(allowed_methods):

        raise ValueError("Invalid SoilGrids sample_method")

    if not set(df["data_status"]).issubset(allowed_statuses):

        raise ValueError("Invalid SoilGrids data_status")

    exact = df["sample_method"] == "exact_pixel"

    fallback = df["sample_method"] == "nearest_valid_pixel"

    no_valid = df["sample_method"] == "no_valid_pixel"

    source_error = df["sample_method"] == "source_error"

    if not (df.loc[exact, "data_status"] == "valid").all():

        raise ValueError("Exact SoilGrids samples must have valid status")

    if not (df.loc[fallback, "data_status"] == "valid").all():

        raise ValueError("Fallback SoilGrids samples must have valid status")

    if not (df.loc[no_valid, "data_status"] == "nodata").all():

        raise ValueError("No-valid-pixel samples must have nodata status")

    if not (df.loc[source_error, "data_status"] == "source_error").all():

        raise ValueError("Source-error samples must have source_error status")

    if not (df.loc[exact, "distance_to_source_m"] == 0).all():

        raise ValueError("Exact SoilGrids samples must have zero source distance")

    if not (df.loc[fallback, "distance_to_source_m"] > 0).all():

        raise ValueError("Fallback SoilGrids samples must have positive source distance")

    if not df.loc[no_valid, "distance_to_source_m"].isna().all():

        raise ValueError("No-valid-pixel samples must have null source distance")

    if not df.loc[source_error, "distance_to_source_m"].isna().all():

        raise ValueError("Source-error samples must have null source distance")

    if not (df.loc[df["data_status"] == "valid", "value"].notna()).all():

        raise ValueError("Valid SoilGrids samples must have numeric values")

    if not (df.loc[df["data_status"] == "nodata", "value"].isna()).all():

        raise ValueError("Nodata SoilGrids samples must have null values")

    if not (df.loc[df["data_status"] == "source_error", "value"].isna()).all():

        raise ValueError("Source-error SoilGrids samples must have null values")

    if not (df.loc[exact, ["source_pixel_row", "source_pixel_col"]].notna().all(axis=1)).all():

        raise ValueError("Exact SoilGrids samples must record source pixel coordinates")

    if not (df.loc[fallback, ["source_pixel_row", "source_pixel_col"]].notna().all(axis=1)).all():

        raise ValueError("Fallback SoilGrids samples must record source pixel coordinates")

    if not (df.loc[no_valid, ["source_pixel_row", "source_pixel_col"]].isna().all(axis=1)).all():

        raise ValueError("No-valid-pixel samples must not record a source pixel")

    if not (df.loc[source_error, ["source_pixel_row", "source_pixel_col"]].isna().all(axis=1)).all():

        raise ValueError("Source-error samples must not record a source pixel")

    expected_locations = list(expected_locations)

    configured = {str(loc["name"]) for loc in expected_locations}

    unexpected = set(df["location"].dropna()) - configured

    if unexpected:

        raise ValueError(f"SoilGrids contains locations not in configuration: {unexpected}")

    if require_complete:

        expected_keys = {

            (str(loc["name"]), property_name, depth, SOIL_QUANTILE)

            for loc in expected_locations

            for property_name in SOIL_PROPERTIES

            for depth in SOIL_DEPTHS

        }

        actual_keys = set(map(tuple, df[key].itertuples(index=False, name=None)))

        if actual_keys != expected_keys:

            missing_keys = sorted(expected_keys - actual_keys)

            extra_keys = sorted(actual_keys - expected_keys)

            raise ValueError(

                f"Incomplete SoilGrids dataset; missing={missing_keys[:3]}, extra={extra_keys[:3]}"

            )





def ingest(locations: Iterable[Mapping[str, Any]] = LOCATIONS) -> Path:

    locations = list(locations)

    print("Starting SoilGrids WebDAV/VRT ingestion")

    frames = []

    for location in locations:

        print(f"Location: {location['name']} ({location['latitude']}, {location['longitude']})")

        frames.append(fetch_soil_for_location(location))

    if not frames:

        raise RuntimeError("No SoilGrids locations configured")



    result = pd.concat(frames, ignore_index=True)

    validate_soil_dataframe(result, locations, require_complete=True)

    if (result["data_status"] == "source_error").any():

        raise SoilGridsSourceUnavailable(

            "SoilGrids source errors occurred; preserving the previous CSV"

        )

    output = SOIL_DIR / SOIL_CSV_NAME

    temporary = output.with_suffix(".tmp.csv")

    try:

        result.to_csv(temporary, index=False)

        temporary.replace(output)

    except OSError as exc:

        if temporary.exists():

            temporary.unlink()

        raise SoilGridsError(f"Could not write SoilGrids CSV {output}: {exc}") from exc

    print(f"Saved {len(result)} SoilGrids rows to {output}")

    return output





if __name__ == "__main__":

    ingest()
