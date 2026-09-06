# Dynamic geocoding utility — not used by the Day 5 ingestion pipeline.
# The pipeline uses pinned coordinates from config/analysis.py for reproducibility.
#
# This function is retained for the Day 6+ application layer, where a user
# or API call may supply a city name that needs to be resolved to coordinates
# before it can be stored in the database or added to LOCATIONS.

import requests

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"


def get_coordinates(city: str) -> tuple[float, float]:
    """
    Resolve a city name to (latitude, longitude) via Open-Meteo geocoding.

    Returns the top result's coordinates. Raises requests.HTTPError on
    API failure and KeyError if no results are returned.
    """
    response = requests.get(GEOCODING_URL, params={"name": city})
    response.raise_for_status()

    data = response.json()
    latitude  = data["results"][0]["latitude"]
    longitude = data["results"][0]["longitude"]

    return latitude, longitude
