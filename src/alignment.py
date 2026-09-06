"""
alignment.py — Day 5: Feature Engineering & Temporal Alignment

Loads raw NDVI and daily weather, computes historical weather features,
aligns observations temporally, adds NDVI lag/change, and saves the
final analytical dataset.

All temporal operations are location-specific. Rolling features, the
alignment merge, and NDVI lag are all computed per location so that no
location's data influences another's features.

Leakage policy: rolling features use shift(1) before rolling(window),
so each row only sees the WINDOW complete days before that date. The
alignment merge is backward, so no future weather enters any row.

NDVI smoothing is deferred — too few observations per location exist
for a statistically meaningful smoother. Raw NDVI is preserved.
"""

import pandas as pd
from pathlib import Path
import sys

BASE_DIR    = Path(__file__).resolve().parent.parent
WEATHER_DIR = BASE_DIR / "data" / "raw" / "weather"
NDVI_DIR    = BASE_DIR / "data" / "raw" / "ndvi"

sys.path.insert(0, str(BASE_DIR))

from config.analysis import START_DATE, END_DATE, ROLLING_WINDOW, LOCATIONS


def validate_inputs(weather: pd.DataFrame, ndvi: pd.DataFrame) -> None:
    """Raise on invalid inputs that would silently corrupt the pipeline."""
    dup_ndvi = ndvi[ndvi.duplicated(subset=["location", "date"], keep=False)]
    if not dup_ndvi.empty:
        raise ValueError(f"Duplicate location/date rows in NDVI:\n{dup_ndvi}")

    dup_weather = weather[weather.duplicated(subset=["location", "date"], keep=False)]
    if not dup_weather.empty:
        raise ValueError(f"Duplicate location/date rows in weather:\n{dup_weather}")

    invalid = ndvi[(ndvi["ndvi"] < -1) | (ndvi["ndvi"] > 1)]
    if not invalid.empty:
        raise ValueError(
            f"NDVI outside [-1, 1]:\n{invalid[['location', 'date', 'ndvi']]}"
        )

    for loc, grp in weather.groupby("location"):
        if not grp["date"].is_monotonic_increasing:
            raise ValueError(f"Weather for '{loc}' is not sorted chronologically.")

    for loc, grp in ndvi.groupby("location"):
        if not grp["date"].is_monotonic_increasing:
            raise ValueError(f"NDVI for '{loc}' is not sorted chronologically.")


def build_weather_features_for_location(
    weather_loc: pd.DataFrame, window: int
) -> pd.DataFrame:
    """
    Add historical rolling weather features to a single location's daily series.

    Uses shift(1) before each rolling aggregation so that a given date's
    feature only includes the WINDOW complete days before it, never the
    current day's weather.
    """
    w = weather_loc.copy()
    n = window

    # Use only the previous complete days to avoid current-day leakage.
    w[f"rainfall_{n}d"]     = w["precipitation"].shift(1).rolling(n).sum()
    w[f"rainy_days_{n}d"]   = w["precipitation"].gt(0).shift(1).rolling(n).sum()
    w[f"max_rainfall_{n}d"] = w["precipitation"].shift(1).rolling(n).max()

    w[f"temperature_{n}d_mean"] = w["temperature"].shift(1).rolling(n).mean()
    w[f"temperature_{n}d_std"]  = w["temperature"].shift(1).rolling(n).std()
    w[f"temperature_{n}d_max"]  = w["temperature"].shift(1).rolling(n).max()

    w[f"humidity_{n}d_mean"] = w["humidity"].shift(1).rolling(n).mean()
    w[f"humidity_{n}d_std"]  = w["humidity"].shift(1).rolling(n).std()

    w[f"wind_speed_{n}d_mean"] = w["wind_speed"].shift(1).rolling(n).mean()
    w[f"wind_speed_{n}d_std"]  = w["wind_speed"].shift(1).rolling(n).std()

    return w


def build_weather_features(weather: pd.DataFrame, window: int) -> pd.DataFrame:
    """Compute rolling features for each location independently."""
    parts = []
    for loc_name, grp in weather.groupby("location", sort=True):
        parts.append(
            build_weather_features_for_location(
                grp.sort_values("date").reset_index(drop=True), window
            )
        )
    return (
        pd.concat(parts, ignore_index=True)
        .sort_values(["location", "date"])
        .reset_index(drop=True)
    )


def align_location(
    ndvi_loc: pd.DataFrame,
    weather_loc: pd.DataFrame,
    window: int
) -> pd.DataFrame:
    """
    Align one location's NDVI observations with its weather features.

    Each NDVI row receives the most recent weather on or before that date
    (backward merge_asof, tolerance = window days). Both inputs belong to
    the same location so cross-location contamination is impossible.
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
    Add per-location NDVI lag and change.

    groupby("location").shift(1) ensures the lag always comes from the
    previous observation of the same location — never across boundaries.
    """
    aligned = aligned.sort_values(["location", "date"]).reset_index(drop=True)
    aligned["ndvi_lag_1"]  = aligned.groupby("location")["ndvi"].shift(1)
    aligned["ndvi_change"] = aligned["ndvi"] - aligned["ndvi_lag_1"]
    return aligned


if __name__ == "__main__":
    weather = pd.read_csv(WEATHER_DIR / "weather_daily.csv",
                          parse_dates=["date"])
    ndvi    = pd.read_csv(NDVI_DIR    / "ndvi.csv",
                          parse_dates=["date"])

    # Keep each location's time series chronological before rolling features.
    weather = weather.sort_values(["location", "date"]).reset_index(drop=True)
    ndvi    = ndvi.sort_values(["location", "date"]).reset_index(drop=True)

    # Catch stale input data that contains a location not in the current config.
    # Prevents silently processing outdated generated files.
    configured = {loc["name"] for loc in LOCATIONS}
    unexpected = set(ndvi["location"].dropna().unique()) - configured
    if unexpected:
        raise ValueError(
            f"NDVI input contains location(s) not in the current configuration: "
            f"{unexpected}. Regenerate data or update LOCATIONS in config/analysis.py."
        )

    validate_inputs(weather, ndvi)

    # Rolling features are computed over the full fetch window (including
    # the history buffer) so they are populated on the first analysis day.
    weather_with_features = build_weather_features(weather, ROLLING_WINDOW)

    # Trim to the analysis window before alignment.
    # END_DATE is exclusive: keep dates in [START_DATE, END_DATE).
    start_date = pd.to_datetime(START_DATE)
    end_date   = pd.to_datetime(END_DATE)
    weather_trimmed = weather_with_features[
        (weather_with_features["date"] >= start_date) &
        (weather_with_features["date"] <  end_date)
    ].copy().reset_index(drop=True)

    # Align per location so each NDVI row only receives same-location weather.
    # Drop 'location' from weather before the merge to avoid _x/_y suffixes;
    # the NDVI 'location' column is the authoritative one.
    aligned_parts = []
    for loc_name in sorted(ndvi["location"].unique()):
        ndvi_loc    = ndvi[ndvi["location"] == loc_name].copy()
        weather_loc = (
            weather_trimmed[weather_trimmed["location"] == loc_name]
            .drop(columns=["location"])
            .copy()
        )
        if weather_loc.empty:
            print(f"WARNING: no weather for '{loc_name}' — skipping.")
            continue
        aligned_parts.append(align_location(ndvi_loc, weather_loc, ROLLING_WINDOW))

    if not aligned_parts:
        raise RuntimeError(
            "No NDVI observations could be aligned with weather data. "
            "Check that weather_daily.csv covers the NDVI observation dates."
        )

    aligned = pd.concat(aligned_parts, ignore_index=True)
    aligned = add_ndvi_temporal_features(aligned)
    aligned["day_of_year"] = aligned["date"].dt.dayofyear
    aligned = aligned.sort_values(["location", "date"]).reset_index(drop=True)

    unmatched = aligned[aligned["temperature"].isnull()]
    if not unmatched.empty:
        print(f"WARNING: {len(unmatched)} NDVI row(s) have no weather match "
              f"(outside {ROLLING_WINDOW}-day tolerance):\n"
              f"{unmatched[['location', 'date']].to_string()}")

    output_file = BASE_DIR / "data" / "processed" / "aligned_data.csv"
    output_file.parent.mkdir(parents=True, exist_ok=True)
    aligned.to_csv(output_file, index=False)
    print(f"Saved {len(aligned)} aligned rows ({aligned['location'].nunique()} "
          f"location(s)) to {output_file}")
