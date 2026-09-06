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

from config.location import get_coordinates
from config.analysis import (
    START_DATE,
    END_DATE,
    WEATHER_HISTORY_DAYS,
    LOCATION
)

# Open-Meteo historical weather archive API
URL = "https://archive-api.open-meteo.com/v1/archive"

if __name__ == "__main__":

    city = LOCATION

    # Convert city name into latitude and longitude
    latitude, longitude = get_coordinates(city)

    print(f"Location : {city}")
    print(f"Latitude : {latitude}")
    print(f"Longitude: {longitude}")

    # Extend the fetch window backwards by WEATHER_HISTORY_DAYS
    # so that rolling features are fully populated on START_DATE.
    # WEATHER_HISTORY_DAYS must be >= ROLLING_WINDOW (both = 7).
    start_date = pd.to_datetime(START_DATE)
    weather_start_date = (
        start_date - pd.Timedelta(days=WEATHER_HISTORY_DAYS)
    ).strftime("%Y-%m-%d")

    print(f"Analysis start date      : {START_DATE}")
    print(f"Weather fetch start date : {weather_start_date}")
    print(f"Weather fetch end date   : {END_DATE}")

    # Hourly variables fetched and aggregated to daily
    weather_params = {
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

    # Fetch from Open-Meteo
    weather_response = requests.get(URL, params=weather_params)
    weather_response.raise_for_status()
    weather_data = weather_response.json()

    # Save raw API response for reproducibility
    with open(WEATHER_DIR / "weather_raw.json", "w") as f:
        json.dump(weather_data, f, indent=4)

    # Build hourly DataFrame
    hourly = weather_data["hourly"]
    weather_df = pd.DataFrame({
        "time":          hourly["time"],
        "temperature":   hourly["temperature_2m"],
        "humidity":      hourly["relative_humidity_2m"],
        "precipitation": hourly["precipitation"],
        "wind_speed":    hourly["wind_speed_10m"]
    })

    weather_df["time"] = pd.to_datetime(weather_df["time"])
    weather_df["date"] = weather_df["time"].dt.date

    # Aggregate hourly → daily.
    # temperature and humidity: daily mean (no min/max from API).
    # precipitation: sum (total daily rainfall in mm).
    # wind_speed: mean (representative daily wind).
    daily_weather = (
        weather_df
        .groupby("date")
        .agg({
            "temperature":   "mean",
            "humidity":      "mean",
            "precipitation": "sum",
            "wind_speed":    "mean"
        })
        .reset_index()
    )

    daily_weather["date"] = pd.to_datetime(daily_weather["date"])

    # Sort chronologically
    daily_weather = daily_weather.sort_values("date").reset_index(drop=True)

    # --- Validation ---
    missing = daily_weather.isnull().sum()
    if missing.any():
        print(f"WARNING: missing values in daily weather:\n{missing[missing > 0]}")

    dup_dates = daily_weather[daily_weather.duplicated(subset=["date"], keep=False)]
    if not dup_dates.empty:
        print(f"WARNING: duplicate dates in daily weather:\n{dup_dates}")

    expected_days = (
        pd.to_datetime(END_DATE) - pd.to_datetime(weather_start_date)
    ).days + 1
    actual_days = len(daily_weather)
    if actual_days != expected_days:
        print(
            f"WARNING: expected {expected_days} daily rows, "
            f"got {actual_days}"
        )

    # Print summary
    print("\nFirst 10 daily records:")
    print(daily_weather.head(10))
    print(f"\nDaily dataset shape: {daily_weather.shape}")
    print("\nData types:")
    print(daily_weather.dtypes)
    print("\nMissing values:")
    print(daily_weather.isnull().sum())

    # Save
    weather_df.to_csv(WEATHER_DIR / "weather.csv", index=False)
    daily_weather.to_csv(WEATHER_DIR / "weather_daily.csv", index=False)

    print(f"\nSaved hourly weather to : {WEATHER_DIR / 'weather.csv'}")
    print(f"Saved daily weather to  : {WEATHER_DIR / 'weather_daily.csv'}")
