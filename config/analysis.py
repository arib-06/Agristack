# Analysis window: start is inclusive, end is exclusive.
START_DATE = "2026-07-01"
END_DATE   = "2026-08-01"

# Historical weather fetched before START_DATE so rolling features
# are fully populated on the first day of the analysis window.
# Must be >= ROLLING_WINDOW.
WEATHER_HISTORY_DAYS = 7

# Window size (days) used for all historical weather features.
ROLLING_WINDOW = 7

# Locations processed by the ingestion pipeline.
# Coordinates are pinned so repeated runs fetch the same data.
# Day 6 will move location management into the database; the pipeline
# stays multi-location capable by iterating over this list.
LOCATIONS = [
    {"name": "Ludhiana", "latitude": 30.9010, "longitude": 75.8573},
]
