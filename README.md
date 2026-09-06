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
Initial target location: Ludhiana

## Tech Stack

- Python, Pandas, NumPy
- Google Earth Engine (Sentinel-2 satellite imagery)
- Open-Meteo (historical weather)
- Scikit-learn
- PostgreSQL / Supabase
- FastAPI
- Next.js

---

## Pipeline — Days 1–5

### Day 1–2: Project Setup

Repository structure initialized. Configuration centralized in `config/`.

```
config/analysis.py   — date range, rolling window, primary location
config/location.py   — geocoding utility (Open-Meteo geocoding API)
```

### Day 3: NDVI Pipeline (`src/ndvi.py`)

Fetches Sentinel-2 surface reflectance data from Google Earth Engine
for the configured location and date range.

**Collection:** `COPERNICUS/S2_SR_HARMONIZED`

**NDVI formula:**

```
NDVI = (B8 - B4) / (B8 + B4)
```

NDVI is calculated directly from the NIR (B8) and Red (B4) bands using
`normalizedDifference`. No scale factor is applied — scale factors such
as 0.0001 apply only to stored index products (e.g. USGS Landsat NDVI
bands), not to ratios computed from reflectance values.

**Quality filtering (SCL):**

Only images where the target pixel is classified as:

- `4` — Vegetation
- `5` — Bare soil

are retained. All other SCL classes (cloud, shadow, water, snow, etc.)
are rejected before NDVI is computed.

**Output:** `data/raw/ndvi/ndvi.csv`

| Column | Description |
|---|---|
| `location` | District name |
| `date` | Observation date (YYYY-MM-DD) |
| `ndvi` | Raw NDVI value (−1 to 1) |
| `cloud_percentage` | Scene-level cloud cover (%) |
| `SCL` | Scene Classification Layer class at target pixel |
| `image_id` | Sentinel-2 granule identifier |

**Validation:** NDVI range check (−1 to 1), duplicate location/date
detection, chronological sort before save.

---

### Day 4: Weather Pipeline (`src/weather.py`)

Fetches hourly weather from the Open-Meteo historical archive API and
aggregates to daily resolution.

**Variables fetched (hourly → daily):**

| Variable | Aggregation | Unit |
|---|---|---|
| `temperature` | mean | °C |
| `humidity` | mean | % |
| `precipitation` | sum | mm |
| `wind_speed` | mean | km/h |

**Historical buffer:**

Weather is fetched starting `WEATHER_HISTORY_DAYS` (= 7) days before
`START_DATE`. This ensures rolling features are fully populated on the
first day of the analysis window.

**Output:**

- `data/raw/weather/weather_raw.json` — raw API response
- `data/raw/weather/weather.csv` — hourly data
- `data/raw/weather/weather_daily.csv` — daily aggregated data

---

### Day 5: Feature Engineering & Temporal Alignment (`src/alignment.py`)

Produces the final aligned feature dataset used for downstream
modelling.

#### Weather rolling features

All features use `shift(1)` before the rolling aggregation. This
ensures that each date's feature describes the `ROLLING_WINDOW` (= 7)
**complete days before** that date. The current day's weather never
enters its own rolling feature.

| Feature | Meaning |
|---|---|
| `rainfall_7d` | Total precipitation over previous 7 days (mm) |
| `rainy_days_7d` | Days with precipitation > 0 in previous 7 days |
| `max_rainfall_7d` | Highest single-day rainfall in previous 7 days (mm) |
| `temperature_7d_mean` | Mean daily temperature over previous 7 days (°C) |
| `temperature_7d_std` | Std dev of daily temperature over previous 7 days (°C) |
| `temperature_7d_max` | Maximum daily temperature over previous 7 days (°C) |
| `humidity_7d_mean` | Mean relative humidity over previous 7 days (%) |
| `humidity_7d_std` | Std dev of relative humidity over previous 7 days (%) |
| `wind_speed_7d_mean` | Mean wind speed over previous 7 days (km/h) |
| `wind_speed_7d_std` | Std dev of wind speed over previous 7 days (km/h) |

#### Temporal alignment

Each NDVI observation is paired with the most recent weather row on or
before that NDVI date using `merge_asof` (backward direction, tolerance
= 7 days). Because the weather rolling features already represent the
historical window before each weather date, and the merge is backward,
every aligned row contains only information that was available on the
NDVI observation date. No future weather information enters any row.

#### NDVI temporal features

| Feature | Meaning |
|---|---|
| `ndvi` | Raw NDVI from Sentinel-2 (preserved, never overwritten) |
| `ndvi_lag_1` | NDVI at the previous observation for the same location |
| `ndvi_change` | NDVI − ndvi_lag_1 (change since previous observation) |
| `day_of_year` | Day of year (1–366), used as a crop-season marker |

NDVI lag is computed with `groupby("location").shift(1)`, ensuring the
previous observation always belongs to the **same location**. No lag
value ever crosses a location boundary. The first observation for each
location has `ndvi_lag_1 = NaN` and `ndvi_change = NaN` — this is
correct and expected.

#### NDVI smoothing — deferred

Temporal smoothing (e.g. weighted least-squares regression over a
moving window, as applied by USGS for Landsat NDVI time series) requires
a statistically meaningful number of observations to produce reliable
estimates. The current dataset contains only 3 observations for
Ludhiana. Applying a smoother to 3 points would either overfit
completely or produce meaningless output.

Raw NDVI is preserved as-is. A `ndvi_smoothed` column will be added in
a future pipeline stage once sufficient observations have been
collected. The implementation will use a causal (past-only) window to
prevent future information from entering a feature intended for
prediction.

#### Output: `data/processed/aligned_data.csv`

23 columns — full schema:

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

All pipeline parameters are centralized in `config/analysis.py`:

```python
START_DATE           = "2026-07-01"   # Analysis window start (inclusive)
END_DATE             = "2026-08-01"   # Analysis window end (exclusive)
WEATHER_HISTORY_DAYS = 7              # Pre-fetch buffer (must be >= ROLLING_WINDOW)
ROLLING_WINDOW       = 7              # Rolling feature window size (days)
LOCATION             = "Ludhiana"     # Primary target location
```

## Project Structure

```
Agristack/
├── config/
│   ├── analysis.py          # Date range, window sizes, location
│   └── location.py          # Geocoding utility
├── data/
│   ├── raw/
│   │   ├── ndvi/ndvi.csv            # Raw NDVI observations
│   │   └── weather/
│   │       ├── weather_raw.json     # Raw API response
│   │       ├── weather.csv          # Hourly weather
│   │       └── weather_daily.csv    # Daily aggregated weather
│   └── processed/
│       └── aligned_data.csv         # Final feature dataset (Day 5 output)
├── src/
│   ├── ndvi.py              # Sentinel-2 NDVI pipeline
│   ├── weather.py           # Open-Meteo weather pipeline
│   └── alignment.py         # Feature engineering & temporal alignment
├── models/                  # Reserved for trained models
├── notebooks/               # Reserved for EDA notebooks
├── api/                     # Reserved for FastAPI backend
└── frontend/                # Reserved for Next.js frontend
```

## Running the Pipeline

Requires Python 3.10+, an authenticated Google Earth Engine account,
and the dependencies below.

```bash
# 1. Fetch NDVI from Sentinel-2 (requires GEE authentication)
python src/ndvi.py

# 2. Fetch weather from Open-Meteo
python src/weather.py

# 3. Build features and aligned dataset
python src/alignment.py
```

Steps 1 and 2 are independent and can be run in either order.
Step 3 requires the outputs of both steps 1 and 2.
