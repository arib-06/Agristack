"""SoilGrids WebDAV/VRT ingestion configuration."""

SOILGRIDS_WEBDAV_BASE_URL = "https://files.isric.org/soilgrids/latest/data"
SOILGRIDS_SOURCE = "SoilGrids 2.0 WebDAV/VRT"
SOIL_WINDOW_KM = 1.0
SOIL_PIXEL_WINDOW_SIZE = 1
SOIL_RESOLUTION_METRES = 250.0
SOIL_SEARCH_RADIUS_METRES = 2500.0
SOIL_SEARCH_METHOD = "nearest_valid_pixel"
SOIL_QUANTILE = "Q0.5"
SOIL_PROPERTIES = ["phh2o", "soc", "nitrogen", "clay", "sand", "silt", "cec", "bdod"]
SOIL_DEPTHS = ["0-5cm", "5-15cm", "15-30cm", "30-60cm", "60-100cm", "100-200cm"]

# clean value = decoded raster integer / official SoilGrids conversion factor.
SOIL_SCALING = {
    "phh2o": (10.0, "pH"),
    "soc": (10.0, "g/kg"),
    "nitrogen": (100.0, "g/kg"),
    "clay": (10.0, "%"),
    "sand": (10.0, "%"),
    "silt": (10.0, "%"),
    "cec": (10.0, "cmol(c)/kg"),
    "bdod": (100.0, "kg/dm3"),
}

SOIL_TIMEOUT_SECONDS = 60
SOIL_MAX_RETRIES = 3
SOIL_RETRY_BACKOFF_SECONDS = 1.0
SOIL_RETRY_STATUS_CODES = {408, 429, 500, 502, 503, 504}
SOIL_CSV_NAME = "soilgrids.csv"
