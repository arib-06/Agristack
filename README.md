# AGRISTACK

Satellite-Driven Crop Intelligence & Irrigation Optimization

## Objective

Build an AI-powered agricultural platform that:

- predicts crop yield
- estimates crop water requirements
- detects crop health using satellite data
- optimizes irrigation schedules

## Scope

Region: Punjab, India  
Granularity: District-level  
Current active location: Ludhiana

The ingestion pipeline is multi-location capable. Adding a new district
requires one entry in `config/analysis.py`. Location management will
move into the database in Day 6.

## Tech Stack

- Python, Pandas, NumPy
- Google Earth Engine (Sentinel-2 satellite imagery)
- Open-Meteo (historical weather)
- Scikit-learn
- PostgreSQL / Supabase
- FastAPI
- Next.js

---

## Current Status

Days 1–5 complete: data ingestion, feature engineering, and temporal
alignment for Ludhiana.

Multi-location processing was validated using Ludhiana and Amritsar.
Amritsar is not part of the current active configuration; it was used
solely to confirm that the pipeline correctly isolates each location's
time series with no cross-location data leakage.

**Next: Day 6 — Database design and data management.**

### SoilGrids (`src/soil.py`)

SoilGrids is read from the official ISRIC WebDAV/VRT source because the
current WCS response returned invalid-looking uniform-zero rasters. The VRT
path is constructed dynamically for each of the eight requested properties,
all six standard depth intervals, and the configurable median `Q0.5`
prediction layer. Rasterio/GDAL reads a small spatial window from the remote
VRT; no global map is downloaded.

Raw integer raster values are retained in `raw_value` and converted with the
official property-specific factors; nodata becomes null. Output is
`data/raw/soil/soilgrids.csv`, with one static record per
location/property/depth/prediction layer. PostgreSQL staging/final DDL and an
idempotent upsert are in `sql/soilgrids.sql`.

```bash
pip install -r requirements.txt
python src/soil.py
```

Add or replace locations only in `config/analysis.py`; SoilGrids iterates
`LOCATIONS` and also accepts location mappings directly for future API use.
The exact requested 250 m cell is preferred. If it is nodata, the pipeline
searches only within `SOIL_SEARCH_RADIUS_METRES` (currently 2,500 m) and may
select the nearest valid cell. This is recorded in `sample_method`,
`distance_to_source_m`, `source_pixel_row`, and `source_pixel_col`;
no-valid-cell results remain null with `data_status=nodata`, and remote
failures are represented as `data_status=source_error` without fabricated
values. This bounded point-window design can later be extended
to aggregate valid pixels intersecting a farm polygon, but SoilGrids should
not be treated as farm-scale ground truth. WGS84 coordinates are transformed
using the VRT CRS, raw values are preserved, official factors are applied,
masked/nodata pixels remain null, retries use bounded backoff, and the CSV is
written atomically only after complete validation. Valid zero pixels remain
valid.

---

## Pipeline

### Day 1–2: Project Setup

Repository structure and configuration initialized.

```
config/analysis.py  — analysis window, rolling window, active locations
config/location.py  — geocoding utility (for future application layer)
```

### Day 3: NDVI (`src/ndvi.py`)

Fetches Sentinel-2 NDVI for each configured location via Google Earth
Engine.

**Collection:** `COPERNICUS/S2_SR_HARMONIZED`

**NDVI:** `(B8 − B4) / (B8 + B4)` computed via `normalizedDifference`.
No scale factor is applied — this is a ratio from reflectance, not a
stored index product.

**Sampling:** point-based at the target coordinate, not a
district-polygon mean.

**Quality filtering (SCL):** only pixels classified as:
- `4` Vegetation
- `5` Bare soil

are retained. Cloud, shadow, water, and snow are rejected.

**Overlapping tile handling:** when two Sentinel-2 orbital tiles cover
the same point on the same date, NDVI is averaged across same-day
granules. The per-granule records will be storable in the Day 6
database.

**Output:** `data/raw/ndvi/ndvi.csv`

| Column | Description |
|---|---|
| `location` | District name |
| `date` | Observation date |
| `ndvi` | Raw NDVI (−1 to 1) |
| `cloud_percentage` | Scene cloud cover (%) |
| `SCL` | SCL class at target pixel |
| `image_id` | Sentinel-2 granule identifier |

### Day 4: Weather (`src/weather.py`)

Fetches hourly weather from Open-Meteo historical archive (Asia/Kolkata
timezone) and aggregates to daily.

| Variable | Daily aggregation | Unit |
|---|---|---|
| `temperature` | mean | °C |
| `humidity` | mean | % |
| `precipitation` | sum | mm |
| `wind_speed` | mean | km/h |

Weather is fetched starting `WEATHER_HISTORY_DAYS` (= 7) before
`START_DATE` to ensure rolling features are fully populated on the
first analysis day.

**Output:** `data/raw/weather/weather_daily.csv` (daily),
`data/raw/weather/weather.csv` (hourly),
`data/raw/weather/weather_raw_<location>.json` (raw API responses)

### Day 5: Feature Engineering & Alignment (`src/alignment.py`)

Produces the final analytical dataset.

#### Location isolation

Every temporal operation is per-location. Rolling weather features,
temporal alignment, and NDVI lag are all computed within each
location's own time series. No location's data influences another's.

#### Weather rolling features

All features use `shift(1)` before `rolling(ROLLING_WINDOW)` so each
date only sees the previous 7 complete days — the current day's weather
never enters its own feature.

| Feature | Meaning |
|---|---|
| `rainfall_7d` | Total precipitation over previous 7 days (mm) |
| `rainy_days_7d` | Days with precipitation > 0 in previous 7 days |
| `max_rainfall_7d` | Peak single-day rainfall in previous 7 days (mm) |
| `temperature_7d_mean` | Mean temperature over previous 7 days (°C) |
| `temperature_7d_std` | Std dev of temperature over previous 7 days (°C) |
| `temperature_7d_max` | Max temperature over previous 7 days (°C) |
| `humidity_7d_mean` | Mean humidity over previous 7 days (%) |
| `humidity_7d_std` | Std dev of humidity over previous 7 days (%) |
| `wind_speed_7d_mean` | Mean wind speed over previous 7 days (km/h) |
| `wind_speed_7d_std` | Std dev of wind speed over previous 7 days (km/h) |

#### Temporal alignment

Each NDVI observation is paired with the most recent weather row on or
before the NDVI date (`merge_asof`, backward, 7-day tolerance). No
future weather enters any row.

#### NDVI temporal features

| Feature | Meaning |
|---|---|
| `ndvi` | Raw NDVI from Sentinel-2 (never overwritten) |
| `ndvi_lag_1` | NDVI at the previous observation for this location |
| `ndvi_change` | `ndvi − ndvi_lag_1` |
| `day_of_year` | Day of year (crop-season marker) |

The first observation per location has `ndvi_lag_1 = NaN` and
`ndvi_change = NaN`. This is expected and correct.

#### NDVI smoothing — deferred

The current dataset has too few observations per location for a
statistically meaningful temporal smoother. Raw NDVI is preserved.
Smoothing will be revisited once sufficient observations exist.

**Output:** `data/processed/aligned_data.csv` — 23 columns:

```
location, date, ndvi, cloud_percentage, SCL, image_id,
temperature, humidity, precipitation, wind_speed,
rainfall_7d, rainy_days_7d, max_rainfall_7d,
temperature_7d_mean, temperature_7d_std, temperature_7d_max,
humidity_7d_mean, humidity_7d_std,
wind_speed_7d_mean, wind_speed_7d_std,
ndvi_lag_1, ndvi_change, day_of_year
```

---

## Configuration

`config/analysis.py` is the single source of truth for pipeline parameters:

```python
START_DATE           = "2026-07-01"  # inclusive
END_DATE             = "2026-08-01"  # exclusive
WEATHER_HISTORY_DAYS = 7             # buffer before START_DATE (must be >= ROLLING_WINDOW)
ROLLING_WINDOW       = 7             # rolling feature window in days

# Fixed coordinates keep ingestion reproducible.
# Add new districts here; Day 6 will manage locations in the database.
LOCATIONS = [
    {"name": "Ludhiana", "latitude": 30.9010, "longitude": 75.8573},
]
```

---

## Project Structure

```
Agristack/
├── config/
│   ├── analysis.py         # Pipeline configuration
│   └── location.py         # Geocoding utility (future application layer)
├── data/
│   ├── raw/                # Generated by ndvi.py and weather.py — not committed
│   │   ├── ndvi/
│   │   ├── soil/
│   │   └── weather/
│   └── processed/          # Generated by alignment.py — not committed
├── src/
│   ├── ndvi.py             # Sentinel-2 NDVI ingestion
│   ├── weather.py          # Open-Meteo weather ingestion
│   └── alignment.py        # Feature engineering and temporal alignment
├── models/                 # Day 7+ — trained models
├── notebooks/              # Day 7+ — EDA
├── api/                    # Day 8+ — FastAPI backend
└── frontend/               # Day 9+ — Next.js
```

Generated data files are excluded from the repository (see `.gitignore`).
Running the pipeline scripts locally produces all required files.

---

## Running the Pipeline

Requires Python 3.10+, an authenticated Google Earth Engine account,
and installed dependencies.

```bash
# Fetch NDVI from Sentinel-2 (requires GEE authentication)
python src/ndvi.py

# Fetch historical weather from Open-Meteo
python src/weather.py

# Fetch SoilGrids static soil properties through the official WebDAV/VRT source
python src/soil.py

# Build feature dataset
python src/alignment.py
```

`ndvi.py` and `weather.py` are independent. `alignment.py` requires
the outputs of both.
