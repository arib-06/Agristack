import pandas as pd
from pathlib import Path
import sys

# Repository root
BASE_DIR = Path(__file__).resolve().parent.parent

# Data directories
WEATHER_DIR = BASE_DIR / "data" / "raw" / "weather"
NDVI_DIR = BASE_DIR / "data" / "raw" / "ndvi"

# Add repository root to Python path
sys.path.insert(0, str(BASE_DIR))

from config.analysis import START_DATE, END_DATE


# Load daily weather
weather = pd.read_csv(
    WEATHER_DIR / "weather_daily.csv"
)

# Load NDVI observations
ndvi = pd.read_csv(
    NDVI_DIR / "ndvi.csv"
)


# Convert dates to datetime
weather["date"] = pd.to_datetime(
    weather["date"]
)

ndvi["date"] = pd.to_datetime(
    ndvi["date"]
)


# Sort weather chronologically
weather = weather.sort_values(
    "date"
).reset_index(drop=True)


# Rainfall features

# Calculate total rainfall during previous 7 complete days
weather["rainfall_7d"] = (
    weather["precipitation"]
    .shift(1)
    .rolling(window=7)
    .sum()
)


# Calculate number of rainy days during previous 7 complete days
weather["rainy_days_7d"] = (
    weather["precipitation"]
    .gt(0)
    .shift(1)
    .rolling(window=7)
    .sum()
)


# Calculate maximum single-day rainfall
# during previous 7 complete days
weather["max_rainfall_7d"] = (
    weather["precipitation"]
    .shift(1)
    .rolling(window=7)
    .max()
)


print("\nRainfall features:")

print(
    weather[
        [
            "date",
            "precipitation",
            "rainfall_7d",
            "rainy_days_7d",
            "max_rainfall_7d"
        ]
    ].tail(15)
)


# Temperature features

# Calculate mean temperature during previous 7 complete days
weather["temperature_7d_mean"] = (
    weather["temperature"]
    .shift(1)
    .rolling(window=7)
    .mean()
)


# Calculate temperature variability during previous 7 complete days
weather["temperature_7d_std"] = (
    weather["temperature"]
    .shift(1)
    .rolling(window=7)
    .std()
)


# Calculate maximum temperature during previous 7 complete days
weather["temperature_7d_max"] = (
    weather["temperature"]
    .shift(1)
    .rolling(window=7)
    .max()
)


print("\nTemperature features:")

print(
    weather[
        [
            "date",
            "temperature",
            "temperature_7d_mean",
            "temperature_7d_std",
            "temperature_7d_max"
        ]
    ].tail(15)
)


# Other weather historical features

# Calculate mean humidity during previous 7 complete days
weather["humidity_7d_mean"] = (
    weather["humidity"]
    .shift(1)
    .rolling(window=7)
    .mean()
)
weather["humidity_7d_std"] = (
    weather["humidity"]
    .shift(1)
    .rolling(window=7)
    .std()
)


# Calculate mean wind speed during previous 7 complete days
weather["wind_speed_7d_mean"] = (
    weather["wind_speed"]
    .shift(1)
    .rolling(window=7)
    .mean()
)
weather["wind_speed_7d_std"] = (
    weather["wind_speed"]
    .shift(1)
    .rolling(window=7)
    .std()
)


# Analysis date range

# Convert analysis dates to datetime
start_date = pd.to_datetime(START_DATE)
end_date = pd.to_datetime(END_DATE)


# Remove historical buffer
weather = weather[
    (weather["date"] >= start_date)
    &
    (weather["date"] < end_date)
].copy()


# Sort both datasets chronologically
weather = weather.sort_values(
    "date"
).reset_index(drop=True)

ndvi = ndvi.sort_values(
    "date"
).reset_index(drop=True)


# Temporal alignment

# Align each NDVI observation with the latest
# available weather feature on or before that date
aligned_data = pd.merge_asof(
    ndvi,
    weather,
    on="date",
    direction="backward",
    tolerance=pd.Timedelta(days=7)
)


# Sort final dataset chronologically
aligned_data = aligned_data.sort_values(
    "date"
).reset_index(drop=True)


# NDVI temporal features

# Previous available NDVI observation
aligned_data["ndvi_lag_1"] = (
    aligned_data["ndvi"].shift(1)
)


# Change in NDVI from previous observation
aligned_data["ndvi_change"] = (
    aligned_data["ndvi"]
    - aligned_data["ndvi_lag_1"]
)

#Temporal Features
aligned_data["day_of_year"] = aligned_data["date"].dt.dayofyear

# Display NDVI temporal features
print("\nNDVI temporal features:")

print(
    aligned_data[
        [
            "date",
            "ndvi",
            "ndvi_lag_1",
            "ndvi_change"
        ]
    ]
)



# Display final aligned agricultural dataset
print("\nFinal aligned agricultural dataset:")

print(aligned_data)


# Display shape
print(
    f"\nShape: {aligned_data.shape}"
)


# Display data types
print("\nData types:")

print(aligned_data.dtypes)


# Display missing values
print("\nMissing values:")

print(aligned_data.isnull().sum())


# Display final date range
if not aligned_data.empty:

    print("\nFinal date range:")

    print(aligned_data["date"].min())

    print(aligned_data["date"].max())


# Save processed dataset

output_file = (
    BASE_DIR
    / "data"
    / "processed"
    / "aligned_data.csv"
)

output_file.parent.mkdir(
    parents=True,
    exist_ok=True
)

aligned_data.to_csv(
    output_file,
    index=False
)


print(
    f"\nSaved to: {output_file}"
)
