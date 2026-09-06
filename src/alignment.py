"""
alignment.py — Day 5: Feature Engineering & Temporal Alignment
==============================================================
Pipeline
--------
  1. Load raw daily weather and raw NDVI observations.
  2. Compute weather rolling features (7-day historical window).
  3. Trim weather to the analysis date range.
  4. Align each NDVI observation with the most recent available
     weather feature via merge_asof (backward, ≤7-day tolerance).
  5. Compute location-aware NDVI temporal features (lag, change).
  6. Add day-of-year as a crop-season temporal marker.
  7. Validate and save the final aligned dataset.

NDVI smoothing — deliberately deferred
---------------------------------------
Only 3 NDVI observations are currently available for Ludhiana
(2026-07-05, 2026-07-10, 2026-07-15).  Any temporal smoother
(e.g. weighted least-squares regression over a moving window,
as used by USGS for Landsat NDVI time series) requires a
statistically meaningful number of observations to produce
reliable estimates.  Three points are insufficient — a smoother
applied here would either overfit completely or produce
meaningless output.

Raw NDVI is preserved as-is.  A smoothed NDVI column
(ndvi_smoothed) will be added in a future pipeline stage once
sufficient observations have been collected.

Temporal leakage policy
------------------------
Weather rolling features use shift(1) before rolling(WINDOW),
ensuring that only the WINDOW complete days *prior* to each
date contribute to that day's feature.  The current day's
weather never enters its own rolling feature.

NDVI lag uses groupby(location).shift(1), ensuring that the
previous observation always belongs to the same location.  No
lag value crosses a location boundary.
"""

import pandas as pd
from pathlib import Path
import sys

# Repository root
BASE_DIR = Path(__file__).resolve().parent.parent

# Data directories
WEATHER_DIR = BASE_DIR / "data" / "raw" / "weather"
NDVI_DIR    = BASE_DIR / "data" / "raw" / "ndvi"

# Add repository root to Python path
sys.path.insert(0, str(BASE_DIR))

from config.analysis import (
    START_DATE,
    END_DATE,
    ROLLING_WINDOW,
    LOCATION
)


def validate_inputs(weather: pd.DataFrame, ndvi: pd.DataFrame) -> None:
    """Run lightweight sanity checks on the raw inputs."""

    # Duplicate location/date checks
    dup_ndvi = ndvi[ndvi.duplicated(subset=["location", "date"], keep=False)]
    if not dup_ndvi.empty:
        raise ValueError(
            f"Duplicate location/date rows found in NDVI data:\n{dup_ndvi}"
        )

    dup_weather = weather[weather.duplicated(subset=["date"], keep=False)]
    if not dup_weather.empty:
        raise ValueError(
            f"Duplicate date rows found in weather data:\n{dup_weather}"
        )

    # NDVI range check
    invalid = ndvi[(ndvi["ndvi"] < -1) | (ndvi["ndvi"] > 1)]
    if not invalid.empty:
        raise ValueError(
            f"NDVI values outside valid range [-1, 1]:\n"
            f"{invalid[['location', 'date', 'ndvi']]}"
        )

    # Chronological order check
    if not weather["date"].is_monotonic_increasing:
        raise ValueError("Weather data is not sorted chronologically.")

    for loc, grp in ndvi.groupby("location"):
        if not grp["date"].is_monotonic_increasing:
            raise ValueError(
                f"NDVI data for location '{loc}' is not sorted chronologically."
            )


def build_weather_features(
    weather: pd.DataFrame,
    window: int
) -> pd.DataFrame:
    """
    Compute rolling historical weather features.

    All features use shift(1) before the rolling aggregation so that
    each row's feature describes the `window` complete days *before*
    that date — the current day's weather never enters its own feature.

    Parameters
    ----------
    weather : daily weather DataFrame, sorted by date.
    window  : rolling window size in days (= ROLLING_WINDOW).

    Returns
    -------
    weather DataFrame with additional feature columns.
    """
    w = window

    # --- Rainfall features ---

    # Total precipitation over the previous `w` complete days (mm)
    weather[f"rainfall_{w}d"] = (
        weather["precipitation"].shift(1).rolling(w).sum()
    )

    # Number of days with measurable rainfall (>0 mm) in previous `w` days
    weather[f"rainy_days_{w}d"] = (
        weather["precipitation"].gt(0).shift(1).rolling(w).sum()
    )

    # Highest single-day rainfall in the previous `w` days (mm)
    weather[f"max_rainfall_{w}d"] = (
        weather["precipitation"].shift(1).rolling(w).max()
    )

    # --- Temperature features ---

    # Mean daily temperature over previous `w` days (°C)
    weather[f"temperature_{w}d_mean"] = (
        weather["temperature"].shift(1).rolling(w).mean()
    )

    # Standard deviation of daily temperature over previous `w` days (°C)
    weather[f"temperature_{w}d_std"] = (
        weather["temperature"].shift(1).rolling(w).std()
    )

    # Maximum daily temperature over previous `w` days (°C)
    weather[f"temperature_{w}d_max"] = (
        weather["temperature"].shift(1).rolling(w).max()
    )

    # --- Humidity features ---

    # Mean relative humidity over previous `w` days (%)
    weather[f"humidity_{w}d_mean"] = (
        weather["humidity"].shift(1).rolling(w).mean()
    )

    # Standard deviation of relative humidity over previous `w` days (%)
    weather[f"humidity_{w}d_std"] = (
        weather["humidity"].shift(1).rolling(w).std()
    )

    # --- Wind features ---

    # Mean wind speed over previous `w` days (km/h)
    weather[f"wind_speed_{w}d_mean"] = (
        weather["wind_speed"].shift(1).rolling(w).mean()
    )

    # Standard deviation of wind speed over previous `w` days (km/h)
    weather[f"wind_speed_{w}d_std"] = (
        weather["wind_speed"].shift(1).rolling(w).std()
    )

    return weather


def add_ndvi_temporal_features(aligned: pd.DataFrame) -> pd.DataFrame:
    """
    Compute NDVI temporal features, strictly per location.

    groupby("location").shift(1) ensures the lag value always
    comes from the chronologically previous observation of the
    *same* location.  No lag value ever crosses a location boundary.

    Features added
    --------------
    ndvi_lag_1  : NDVI at the previous observation for this location.
    ndvi_change : Change in NDVI since the previous observation
                  (current NDVI − ndvi_lag_1).
    """
    aligned = aligned.sort_values(["location", "date"]).reset_index(drop=True)

    aligned["ndvi_lag_1"] = (
        aligned.groupby("location")["ndvi"].shift(1)
    )

    aligned["ndvi_change"] = aligned["ndvi"] - aligned["ndvi_lag_1"]

    return aligned


if __name__ == "__main__":

    # ------------------------------------------------------------------ #
    # 1. Load raw data
    # ------------------------------------------------------------------ #
    weather = pd.read_csv(WEATHER_DIR / "weather_daily.csv")
    ndvi    = pd.read_csv(NDVI_DIR    / "ndvi.csv")

    # Parse dates
    weather["date"] = pd.to_datetime(weather["date"])
    ndvi["date"]    = pd.to_datetime(ndvi["date"])

    # Ensure the NDVI dataset carries a location column.
    # ndvi.py now writes this column; if an older file is loaded
    # without it, we inject the single known location so the
    # location-aware lag logic works correctly.
    if "location" not in ndvi.columns:
        print(
            f"INFO: 'location' column absent from ndvi.csv — "
            f"injecting '{LOCATION}' for all rows."
        )
        ndvi.insert(0, "location", LOCATION)

    # Sort chronologically within each location
    weather = weather.sort_values("date").reset_index(drop=True)
    ndvi    = ndvi.sort_values(["location", "date"]).reset_index(drop=True)

    # ------------------------------------------------------------------ #
    # 2. Validate inputs
    # ------------------------------------------------------------------ #
    validate_inputs(weather, ndvi)

    # ------------------------------------------------------------------ #
    # 3. Compute weather rolling features
    # ------------------------------------------------------------------ #
    # Rolling features are computed over the full weather history
    # (including the pre-analysis buffer) so that the first rows of
    # the analysis window have fully populated features.
    weather = build_weather_features(weather, ROLLING_WINDOW)

    print(f"\nWeather rolling features (last {ROLLING_WINDOW + 5} rows):")
    feature_cols = [
        "date", "precipitation",
        f"rainfall_{ROLLING_WINDOW}d",
        f"rainy_days_{ROLLING_WINDOW}d",
        f"max_rainfall_{ROLLING_WINDOW}d",
        f"temperature_{ROLLING_WINDOW}d_mean",
        f"humidity_{ROLLING_WINDOW}d_mean",
        f"wind_speed_{ROLLING_WINDOW}d_mean"
    ]
    print(weather[feature_cols].tail(ROLLING_WINDOW + 5).to_string())

    # ------------------------------------------------------------------ #
    # 4. Trim weather to analysis date range
    # ------------------------------------------------------------------ #
    # The historical buffer rows (before START_DATE) were needed only to
    # populate the rolling features.  They are removed before the merge
    # so they cannot leak into the aligned output.
    start_date = pd.to_datetime(START_DATE)
    end_date   = pd.to_datetime(END_DATE)

    weather_trimmed = weather[
        (weather["date"] >= start_date) & (weather["date"] < end_date)
    ].copy().reset_index(drop=True)

    # ------------------------------------------------------------------ #
    # 5. Temporal alignment — merge_asof
    # ------------------------------------------------------------------ #
    # Each NDVI observation is paired with the most recent weather row
    # on or before that NDVI date (backward merge, ≤7-day tolerance).
    #
    # Because the weather rolling features already represent the
    # *historical* window before each weather date, and we merge
    # backward, the resulting aligned row contains only information
    # that would have been available on the NDVI observation date.
    # No future weather information enters any aligned row.
    aligned = pd.merge_asof(
        ndvi.sort_values("date"),
        weather_trimmed.sort_values("date"),
        on="date",
        direction="backward",
        tolerance=pd.Timedelta(days=ROLLING_WINDOW)
    )

    # ------------------------------------------------------------------ #
    # 6. NDVI temporal features (location-aware)
    # ------------------------------------------------------------------ #
    aligned = add_ndvi_temporal_features(aligned)

    # ------------------------------------------------------------------ #
    # 7. Day-of-year — useful as a crop-season/phenology marker
    # ------------------------------------------------------------------ #
    aligned["day_of_year"] = aligned["date"].dt.dayofyear

    # ------------------------------------------------------------------ #
    # 8. Final sort and output validation
    # ------------------------------------------------------------------ #
    aligned = aligned.sort_values(["location", "date"]).reset_index(drop=True)

    print("\nNDVI temporal features:")
    print(aligned[["location", "date", "ndvi", "ndvi_lag_1", "ndvi_change"]].to_string())

    print("\nFinal aligned dataset:")
    print(aligned.to_string())

    print(f"\nShape: {aligned.shape}")
    print("\nData types:")
    print(aligned.dtypes)
    print("\nMissing values:")
    print(aligned.isnull().sum())

    if not aligned.empty:
        print(f"\nDate range: {aligned['date'].min().date()} → {aligned['date'].max().date()}")

    # Warn if any NDVI observation got no weather match
    unmatched = aligned[aligned["temperature"].isnull()]
    if not unmatched.empty:
        print(
            f"\nWARNING: {len(unmatched)} NDVI row(s) have no weather match "
            f"(outside {ROLLING_WINDOW}-day tolerance):\n"
            f"{unmatched[['location', 'date']]}"
        )

    # ------------------------------------------------------------------ #
    # 9. Save
    # ------------------------------------------------------------------ #
    output_file = BASE_DIR / "data" / "processed" / "aligned_data.csv"
    output_file.parent.mkdir(parents=True, exist_ok=True)

    aligned.to_csv(output_file, index=False)
    print(f"\nSaved to: {output_file}")
