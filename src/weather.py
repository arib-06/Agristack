import json
import requests
import pandas as pd
from pathlib import Path
import sys

# Repository root
BASE_DIR = Path(__file__).resolve().parent.parent

# Weather output directory
WEATHER_DIR = BASE_DIR / "data" / "raw" / "weather"
WEATHER_DIR.mkdir(parents=True, exist_ok=True)

# Add repository root to Python path
sys.path.insert(0, str(BASE_DIR))

from config.analysis import (
    START_DATE,
    END_DATE,
    WEATHER_HISTORY_DAYS,
    LOCATIONS
)

# Open-Meteo historical weather archive API
URL = "https://archive-api.open-meteo.com/v1/archive"


def fetch_weather_for_location(
    city: str,
    latitude: float,
    longitude: float,
    weather_start_date: str
) -> pd.DataFrame:
    """
    Fetch daily weather from Open-Meteo for a single location.

    Fetches hourly data and aggregates to daily:
      temperature   → mean (°C)
      humidity      → mean (%)
      precipitation → sum  (mm)
      wind_speed    → mean (km/h)

    The fetch window starts at weather_start_date (= START_DATE minus
    WEATHER_HISTORY_DAYS buffer) so rolling features are fully
    populated on the first day of the analysis window.

    Returns a daily DataFrame with a leading 'location' column.
    """
    print(f"\n--- {city} ---")
    print(f"Latitude : {latitude}")
    print(f"Longitude: {longitude}")

    params = {
        "latitude":   latitude,
        "longitude":  longitude,
        "timezone":   "Asia/Kolkata",
        "start_date": weather_start_date,
        "end_date":   END_DATE,
        "hourly": ",".join([
            "temperature_2m",
            "relative_humidity_2m",
            "precipitation",
            "wind_speed_10m"
        ])
    }

    response = requests.get(URL, params=params)
    response.raise_for_status()
    data = response.json()

    hourly = data["hourly"]
    hourly_df = pd.DataFrame({
        "time":          hourly["time"],
        "temperature":   hourly["temperature_2m"],
        "humidity":      hourly["relative_humidity_2m"],
        "precipitation": hourly["precipitation"],
        "wind_speed":    hourly["wind_speed_10m"]
    })
    hourly_df["time"] = pd.to_datetime(hourly_df["time"])
    hourly_df["date"] = hourly_df["time"].dt.date

    daily = (
        hourly_df
        .groupby("date")
        .agg({
            "temperature":   "mean",
            "humidity":      "mean",
            "precipitation": "sum",
            "wind_speed":    "mean"
        })
        .reset_index()
    )
    daily["date"]     = pd.to_datetime(daily["date"])
    daily["location"] = city
    daily = daily[["location", "date", "temperature", "humidity",
                   "precipitation", "wind_speed"]]
    daily = daily.sort_values("date").reset_index(drop=True)

    # --- Validation ---
    missing = daily.isnull().sum()
    if missing.any():
        print(f"  WARNING: missing values:\n  {missing[missing > 0].to_dict()}")

    expected_days = (
        pd.to_datetime(END_DATE) - pd.to_datetime(weather_start_date)
    ).days + 1
    if len(daily) != expected_days:
        print(
            f"  WARNING: expected {expected_days} daily rows, got {len(daily)}"
        )

    print(f"  Rows         : {len(daily)}")
    print(f"  Date range   : {daily['date'].min().date()} → {daily['date'].max().date()}")

    return daily, data   # return raw JSON too for per-location save


if __name__ == "__main__":

    start_date = pd.to_datetime(START_DATE)
    weather_start_date = (
        start_date - pd.Timedelta(days=WEATHER_HISTORY_DAYS)
    ).strftime("%Y-%m-%d")

    print(f"Analysis start date      : {START_DATE}")
    print(f"Weather fetch start date : {weather_start_date}")
    print(f"Weather fetch end date   : {END_DATE}")

    all_daily  = []
    all_hourly = []

    for loc in LOCATIONS:
        daily_df, raw_json = fetch_weather_for_location(
            city=loc["name"],
            latitude=loc["latitude"],
            longitude=loc["longitude"],
            weather_start_date=weather_start_date
        )
        all_daily.append(daily_df)

        # Save per-location raw JSON for reproducibility
        raw_path = WEATHER_DIR / f"weather_raw_{loc['name'].lower()}.json"
        with open(raw_path, "w") as f:
            json.dump(raw_json, f, indent=4)
        print(f"  Raw JSON saved to: {raw_path}")

        # Build per-location hourly for the combined hourly file
        hourly = raw_json["hourly"]
        h = pd.DataFrame({
            "time":          hourly["time"],
            "temperature":   hourly["temperature_2m"],
            "humidity":      hourly["relative_humidity_2m"],
            "precipitation": hourly["precipitation"],
            "wind_speed":    hourly["wind_speed_10m"]
        })
        h["location"] = loc["name"]
        h["time"]     = pd.to_datetime(h["time"])
        all_hourly.append(h[["location", "time", "temperature",
                              "humidity", "precipitation", "wind_speed"]])

    # Combine
    daily_all  = pd.concat(all_daily,  ignore_index=True)
    hourly_all = pd.concat(all_hourly, ignore_index=True)

    daily_all  = daily_all.sort_values(
        ["location", "date"]
    ).reset_index(drop=True)

    hourly_all = hourly_all.sort_values(
        ["location", "time"]
    ).reset_index(drop=True)

    # Save — keep weather_raw.json as Ludhiana for backward compatibility
    ludhiana_json_path = WEATHER_DIR / "weather_raw_ludhiana.json"
    if ludhiana_json_path.exists():
        import shutil
        shutil.copy(ludhiana_json_path, WEATHER_DIR / "weather_raw.json")

    hourly_all.to_csv(WEATHER_DIR / "weather.csv",       index=False)
    daily_all.to_csv( WEATHER_DIR / "weather_daily.csv", index=False)

    print(f"\n=== Combined weather output ===")
    print(f"Daily rows  : {len(daily_all)}")
    print(f"Locations   : {sorted(daily_all['location'].unique())}")
    print(f"\nFirst 5 rows per location:")
    for loc_name, grp in daily_all.groupby("location"):
        print(f"\n  {loc_name}:")
        print(grp.head(5).to_string(index=False))
    print(f"\nMissing values: {daily_all.isnull().sum().to_dict()}")
    print(f"\nSaved hourly to : {WEATHER_DIR / 'weather.csv'}")
    print(f"Saved daily to  : {WEATHER_DIR / 'weather_daily.csv'}")
