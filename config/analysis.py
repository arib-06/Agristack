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

# Primary analysis location.
# Used by ndvi.py and weather.py as the default target.
LOCATION = "Ludhiana"
