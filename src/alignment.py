"""
alignment.py — Day 5: Feature Engineering & Temporal Alignment
==============================================================
Pipeline
--------
  1. Load raw daily weather (multi-location) and raw NDVI observations.
  2. Compute weather rolling features independently per location.
  3. Trim weather to the analysis date range.
  4. Align each NDVI observation with the most recent available
     weather feature for the SAME location via per-location merge_asof
     (backward, ≤7-day tolerance).
  5. Compute location-aware NDVI temporal features (lag, change).
  6. Add day-of-year as a crop-season temporal marker.
  7. Validate and save the final aligned dataset.

Multi-location design
---------------------
All operations that are temporal in nature (rolling features, NDVI lag,
temporal alignment) are performed strictly within each location's own
time series.  No data from one location ever influences features for
another location.

  Ludhiana weather series → Ludhiana rolling features
  Amritsar weather series → Amritsar rolling features

  merge_asof(Ludhiana NDVI, Ludhiana weather)
  merge_asof(Amritsar NDVI, Amritsar weather)

  groupby("location").shift(1) for NDVI lag

NDVI smoothing — deliberately deferred
---------------------------------------
The combined dataset has only ~3 observations per location (6 total).
Any temporal smoother requires a statistically meaningful number of
observations per location to produce reliable estimates.  Three points
per location are insufficient — a smoother applied here would either
overfit completely or produce meaningless output.

Raw NDVI is preserved as-is.  A smoothed NDVI column (ndvi_smoothed)
will be added in a future pipeline stage once sufficient per-location
observations have been collected.

Temporal leakage policy
------------------------
Weather rolling features use shift(1) before rolling(WINDOW) within
each location group, ensuring that only the WINDOW complete days
*prior* to each date contribute to that date's feature.

NDVI lag uses groupby(location).shift(1), ensuring the previous
observation always belongs to the same location.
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
    """Lightweight sanity checks on the raw multi-location inputs."""

    # Duplicate (location, date) checks for both datasets
    dup_ndvi = ndvi[ndvi.duplicated(subset=["location", "date"], keep=False)]
    if not dup_ndvi.empty:
        raise ValueError(
            f"Duplicate location/date rows in NDVI data:\n{dup_ndvi}"
        )

    dup_weather = weather[
        weather.duplicated(subset=["location", "date"], keep=False)
    ]
    if not dup_weather.empty:
        raise ValueError(
            f"Duplicate location/date rows in weather data:\n{dup_weather}"
        )

    # NDVI range check
    invalid = ndvi[(ndvi["ndvi"] < -1) | (ndvi["ndvi"] > 1)]
    if not invalid.empty:
        raise ValueError(
            f"NDVI values outside valid range [-1, 1]:\n"
            f"{invalid[['location', 'date', 'ndvi']]}"
        )

    # Chronological order within each location
    for loc, grp in weather.groupby("location"):
        if not grp["date"].is_monotonic_increasing:
            raise ValueError(
                f"Weather data for '{loc}' is not sorted chronologically."
            )

    for loc, grp in ndvi.groupby("location"):
        if not grp["date"].is_monotonic_increasing:
            raise ValueError(
                f"NDVI data for '{loc}' is not sorted chronologically."
            )


def build_weather_features_for_location(
    weather_loc: pd.DataFrame,
    window: int
) -> pd.DataFrame:
    """
    Compute rolling historical weather features for a single location's
    daily weather series.

    All features use shift(1) before the rolling aggregation so that
    each row's feature describes the `window` complete days *before*
    that date — the current day's weather never enters its own feature.

    Parameters
    ----------
    weather_loc : daily weather DataFrame for ONE location, sorted by date.
    window      : rolling window size in days.

    Returns
    -------
    Copy of weather_loc with additional feature columns appended.
    """
    w = weather_loc.copy()
    n = window

    # Rainfall
    w[f"rainfall_{n}d"]     = w["precipitation"].shift(1).rolling(n).sum()
    w[f"rainy_days_{n}d"]   = w["precipitation"].gt(0).shift(1).rolling(n).sum()
    w[f"max_rainfall_{n}d"] = w["precipitation"].shift(1).rolling(n).max()

    # Temperature
    w[f"temperature_{n}d_mean"] = w["temperature"].shift(1).rolling(n).mean()
    w[f"temperature_{n}d_std"]  = w["temperature"].shift(1).rolling(n).std()
    w[f"temperature_{n}d_max"]  = w["temperature"].shift(1).rolling(n).max()

    # Humidity
    w[f"humidity_{n}d_mean"] = w["humidity"].shift(1).rolling(n).mean()
    w[f"humidity_{n}d_std"]  = w["humidity"].shift(1).rolling(n).std()

    # Wind
    w[f"wind_speed_{n}d_mean"] = w["wind_speed"].shift(1).rolling(n).mean()
    w[f"wind_speed_{n}d_std"]  = w["wind_speed"].shift(1).rolling(n).std()

    return w


def build_weather_features(weather: pd.DataFrame, window: int) -> pd.DataFrame:
    """
    Apply build_weather_features_for_location to every location
    independently, then reassemble into one DataFrame.

    This guarantees Ludhiana's rolling features are computed only from
    Ludhiana's weather, and Amritsar's only from Amritsar's weather.
    """
    parts = []
    for loc_name, grp in weather.groupby("location", sort=True):
        grp_sorted = grp.sort_values("date").reset_index(drop=True)
        grp_with_features = build_weather_features_for_location(grp_sorted, window)
        parts.append(grp_with_features)

    result = pd.concat(parts, ignore_index=True)
    result = result.sort_values(["location", "date"]).reset_index(drop=True)
    return result


def align_location(
    ndvi_loc: pd.DataFrame,
    weather_loc: pd.DataFrame,
    window: int
) -> pd.DataFrame:
    """
    Perform temporal alignment for a SINGLE location.

    Each NDVI observation is paired with the most recent weather row
    on or before that NDVI date (backward merge_asof, ≤window-day
    tolerance).  Because both inputs belong to the same location,
    no cross-location contamination is possible.
    """
    return pd.merge_asof(
        ndvi_loc.sort_values("date"),
        weather_loc.sort_values("date"),
        on="date",
        direction="backward",
        tolerance=pd.Timedelta(days=window)
    )


def add_ndvi_temporal_features(aligned: pd.DataFrame) -> pd.DataFrame:
    """
    Compute NDVI temporal features strictly per location.

    groupby("location").shift(1) ensures the lag value always comes
    from the chronologically previous observation of the *same*
    location.  No lag value ever crosses a location boundary.

    Features added
    --------------
    ndvi_lag_1  : NDVI at the previous observation for this location.
    ndvi_change : current NDVI − ndvi_lag_1.
    """
    aligned = aligned.sort_values(["location", "date"]).reset_index(drop=True)
    aligned["ndvi_lag_1"]  = aligned.groupby("location")["ndvi"].shift(1)
    aligned["ndvi_change"] = aligned["ndvi"] - aligned["ndvi_lag_1"]
    return aligned


if __name__ == "__main__":

    # ------------------------------------------------------------------ #
    # 1. Load raw data
    # ------------------------------------------------------------------ #
    weather = pd.read_csv(WEATHER_DIR / "weather_daily.csv")
    ndvi    = pd.read_csv(NDVI_DIR    / "ndvi.csv")

    weather["date"] = pd.to_datetime(weather["date"])
    ndvi["date"]    = pd.to_datetime(ndvi["date"])

    # Ensure the NDVI dataset carries a location column.
    if "location" not in ndvi.columns:
        print(
            f"INFO: 'location' column absent from ndvi.csv — "
            f"injecting '{LOCATION}' for all rows."
        )
        ndvi.insert(0, "location", LOCATION)

    # Ensure the weather dataset carries a location column.
    if "location" not in weather.columns:
        print(
            f"INFO: 'location' column absent from weather_daily.csv — "
            f"injecting '{LOCATION}' for all rows."
        )
        weather.insert(0, "location", LOCATION)

    # Sort chronologically within each location
    weather = weather.sort_values(["location", "date"]).reset_index(drop=True)
    ndvi    = ndvi.sort_values(["location", "date"]).reset_index(drop=True)

    # ------------------------------------------------------------------ #
    # 2. Validate inputs
    # ------------------------------------------------------------------ #
    validate_inputs(weather, ndvi)
    print("Input validation passed.")

    # ------------------------------------------------------------------ #
    # 3. Compute weather rolling features — independently per location
    # ------------------------------------------------------------------ #
    weather_with_features = build_weather_features(weather, ROLLING_WINDOW)

    print(f"\nWeather rolling features sample (last 5 rows per location):")
    feature_preview_cols = [
        "location", "date", "precipitation",
        f"rainfall_{ROLLING_WINDOW}d",
        f"rainy_days_{ROLLING_WINDOW}d",
        f"temperature_{ROLLING_WINDOW}d_mean",
        f"humidity_{ROLLING_WINDOW}d_mean"
    ]
    for loc_name, grp in weather_with_features.groupby("location"):
        print(f"\n  {loc_name} (last 5 rows):")
        print(grp[feature_preview_cols].tail(5).to_string(index=False))

    # ------------------------------------------------------------------ #
    # 4. Trim weather to the analysis date range
    # ------------------------------------------------------------------ #
    start_date = pd.to_datetime(START_DATE)
    end_date   = pd.to_datetime(END_DATE)

    weather_trimmed = weather_with_features[
        (weather_with_features["date"] >= start_date) &
        (weather_with_features["date"] <  end_date)
    ].copy().reset_index(drop=True)

    # ------------------------------------------------------------------ #
    # 5. Temporal alignment — per location
    # ------------------------------------------------------------------ #
    # merge_asof is performed separately for each location so that
    # an NDVI observation from Amritsar can ONLY be paired with
    # Amritsar weather, never Ludhiana weather.
    #
    # The 'location' column exists in both NDVI and weather DataFrames.
    # We drop it from the weather side before the merge so pandas does
    # not produce location_x / location_y suffixes — the NDVI location
    # column is the authoritative one.
    aligned_parts = []
    for loc_name in sorted(ndvi["location"].unique()):
        ndvi_loc    = ndvi[ndvi["location"] == loc_name].copy()
        weather_loc = weather_trimmed[
            weather_trimmed["location"] == loc_name
        ].drop(columns=["location"]).copy()

        if weather_loc.empty:
            print(
                f"WARNING: no trimmed weather data for '{loc_name}' — "
                f"skipping alignment for this location."
            )
            continue

        merged = align_location(ndvi_loc, weather_loc, ROLLING_WINDOW)
        aligned_parts.append(merged)

    aligned = pd.concat(aligned_parts, ignore_index=True)

    # ------------------------------------------------------------------ #
    # 6. NDVI temporal features (location-aware)
    # ------------------------------------------------------------------ #
    aligned = add_ndvi_temporal_features(aligned)

    # ------------------------------------------------------------------ #
    # 7. Day-of-year
    # ------------------------------------------------------------------ #
    aligned["day_of_year"] = aligned["date"].dt.dayofyear

    # ------------------------------------------------------------------ #
    # 8. Final sort
    # ------------------------------------------------------------------ #
    aligned = aligned.sort_values(["location", "date"]).reset_index(drop=True)

    # ------------------------------------------------------------------ #
    # 9. Output validation
    # ------------------------------------------------------------------ #
    print("\n=== NDVI temporal features ===")
    print(
        aligned[["location", "date", "ndvi", "ndvi_lag_1", "ndvi_change"]]
        .to_string(index=False)
    )

    print(f"\n=== Final aligned dataset ===")
    print(aligned.to_string())

    print(f"\nShape: {aligned.shape}")

    print("\nData types:")
    print(aligned.dtypes)

    print("\nMissing values:")
    print(aligned.isnull().sum())

    print(f"\nRows per location:")
    print(aligned["location"].value_counts().to_string())

    if not aligned.empty:
        for loc_name, grp in aligned.groupby("location"):
            print(
                f"  {loc_name}: "
                f"{grp['date'].min().date()} → {grp['date'].max().date()}"
            )

    # Warn on any unmatched NDVI rows
    unmatched = aligned[aligned["temperature"].isnull()]
    if not unmatched.empty:
        print(
            f"\nWARNING: {len(unmatched)} NDVI row(s) have no weather match "
            f"(outside {ROLLING_WINDOW}-day tolerance):\n"
            f"{unmatched[['location', 'date']].to_string()}"
        )

    # ------------------------------------------------------------------ #
    # 10. Save
    # ------------------------------------------------------------------ #
    output_file = BASE_DIR / "data" / "processed" / "aligned_data.csv"
    output_file.parent.mkdir(parents=True, exist_ok=True)
    aligned.to_csv(output_file, index=False)
    print(f"\nSaved to: {output_file}")
