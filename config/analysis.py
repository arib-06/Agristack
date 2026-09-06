# Analysis configuration
# Central place for all parameters used across the pipeline.
# Change values here; all scripts pick them up automatically.

# Analysis date range (inclusive start, exclusive end)
START_DATE = "2026-07-01"
END_DATE   = "2026-08-01"

# Days of weather history to fetch before START_DATE.
# Must be >= ROLLING_WINDOW so that rolling features are fully
# populated on the first day of the analysis window.
WEATHER_HISTORY_DAYS = 7

# Rolling-window size (days) used for all weather features.
# Keep in sync with WEATHER_HISTORY_DAYS.
ROLLING_WINDOW = 7

# All target locations processed by the pipeline.
# Each entry is a dict with keys: name, latitude, longitude.
# Coordinates are pinned here so the pipeline is reproducible
# without a live geocoding call at runtime.
LOCATIONS = [
    {"name": "Ludhiana", "latitude": 30.9010,  "longitude": 75.8573},
    {"name": "Amritsar", "latitude": 31.6340,  "longitude": 74.8723},
]

# Convenience alias — the first entry is the primary location.
# Kept for any code that still references LOCATION (singular).
LOCATION = LOCATIONS[0]["name"]
