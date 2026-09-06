import json
import requests
import pandas as pd
from pathlib import Path
import sys

BASE_DIR    = Path(__file__).resolve().parent.parent
WEATHER_DIR = BASE_DIR / "data" / "raw" / "weather"
WEATHER_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(BASE_DIR))

from config.analysis import START_DATE, END_DATE, WEATHER_HISTORY_DAYS, LOCATIONS

URL = "https://archive-api.open-meteo.com/v1/archive"


def fetch_weather_for_location(
    city: str,
    latitude: float,
    longitude: float,
    fetch_start: str
) -> tuple[pd.DataFrame, dict]:
    """
    Fetch hourly weather from Open-Meteo and aggregate to daily.

    fetch_start is earlier than START_DATE by WEATHER_HISTORY_DAYS so
    rolling features are fully populated on the first analysis day.

    The API end_date is END_DATE. Because END_DATE is exclusive in our
    convention but Open-Meteo's end_date is inclusive, the returned data
    includes that day. The extra day is trimmed in alignment.py when
    weather is restricted to [START_DATE, END_DATE).

    Daily aggregation:
        temperature   → mean (°C)
        humidity      → mean (%)
        precipitation → sum  (mm)
        wind_speed    → mean (km/h)

    Returns (daily_df, raw_api_response).
    """
    print(f"Fetching weather for {city}...")

    params = {
        "latitude":   latitude,
        "longitude":  longitude,
        "timezone":   "Asia/Kolkata",
        "start_date": fetch_start,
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
        .agg(temperature=("temperature", "mean"),
             humidity=("humidity", "mean"),
             precipitation=("precipitation", "sum"),
             wind_speed=("wind_speed", "mean"))
        .reset_index()
    )
    daily["date"]     = pd.to_datetime(daily["date"])
    daily["location"] = city
    daily = (
        daily[["location", "date", "temperature", "humidity",
               "precipitation", "wind_speed"]]
        .sort_values("date")
        .reset_index(drop=True)
    )

    missing = daily.isnull().sum()
    if missing.any():
        print(f"  WARNING {city}: missing values — {missing[missing > 0].to_dict()}")

    # Expected rows = days from fetch_start up to and including END_DATE.
    expected = (pd.to_datetime(END_DATE) - pd.to_datetime(fetch_start)).days + 1
    if len(daily) != expected:
        print(f"  WARNING {city}: expected {expected} daily rows, got {len(daily)}")

    print(f"  {city}: {len(daily)} daily rows, "
          f"{daily['date'].min().date()} → {daily['date'].max().date()}")
    return daily, data


if __name__ == "__main__":
    fetch_start = (
        pd.to_datetime(START_DATE) - pd.Timedelta(days=WEATHER_HISTORY_DAYS)
    ).strftime("%Y-%m-%d")

    print(f"Analysis window : {START_DATE} → {END_DATE} (exclusive)")
    print(f"Fetching from   : {fetch_start} (includes {WEATHER_HISTORY_DAYS}-day buffer)")

    all_daily  = []
    all_hourly = []

    for loc in LOCATIONS:
        daily_df, raw_json = fetch_weather_for_location(
            city=loc["name"],
            latitude=loc["latitude"],
            longitude=loc["longitude"],
            fetch_start=fetch_start
        )
        all_daily.append(daily_df)

        raw_path = WEATHER_DIR / f"weather_raw_{loc['name'].lower()}.json"
        with open(raw_path, "w") as f:
            json.dump(raw_json, f, indent=4)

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
        all_hourly.append(
            h[["location", "time", "temperature", "humidity",
               "precipitation", "wind_speed"]]
        )

    daily_all = (
        pd.concat(all_daily, ignore_index=True)
        .sort_values(["location", "date"])
        .reset_index(drop=True)
    )
    hourly_all = (
        pd.concat(all_hourly, ignore_index=True)
        .sort_values(["location", "time"])
        .reset_index(drop=True)
    )

    hourly_all.to_csv(WEATHER_DIR / "weather.csv",       index=False)
    daily_all.to_csv( WEATHER_DIR / "weather_daily.csv", index=False)

    print(f"Saved {len(hourly_all)} hourly rows to {WEATHER_DIR / 'weather.csv'}")
    print(f"Saved {len(daily_all)} daily rows to {WEATHER_DIR / 'weather_daily.csv'}")
