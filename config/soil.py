"""SoilGrids ingestion configuration."""

SOILGRIDS_BASE_URL = "https://maps.isric.org/mapserv"
SOILGRIDS_VERSION = "2.0.1"
SOILGRIDS_SOURCE = "SoilGrids 2.0"
SOIL_SUBSETTING_CRS = "EPSG:152160"
SOIL_OUTPUT_CRS = "EPSG:152160"
SOIL_SUBSETTING_CRS_URI = "http://www.opengis.net/def/crs/EPSG/0/152160"
SOIL_OUTPUT_CRS_URI = SOIL_SUBSETTING_CRS_URI
SOIL_WINDOW_KM = 1.0
SOIL_WINDOW_METRES = SOIL_WINDOW_KM * 1000.0
SOIL_RESOLUTION_METRES = 250.0
SOIL_REQUEST_FORMAT = "GEOTIFF_INT16"
SOIL_QUANTILE = "Q0.5"
SOIL_PROPERTIES = ["phh2o", "soc", "nitrogen", "clay", "sand", "silt", "cec", "bdod"]
SOIL_DEPTHS = ["0-5cm", "5-15cm", "15-30cm", "30-60cm", "60-100cm", "100-200cm"]

# clean value = raw integer / factor, per the official SoilGrids specification.
SOIL_SCALING = {
    "phh2o": (10.0, "pH"), "soc": (10.0, "g/kg"), "nitrogen": (100.0, "g/kg"),
    "clay": (10.0, "%"), "sand": (10.0, "%"), "silt": (10.0, "%"),
    "cec": (10.0, "cmol(c)/kg"), "bdod": (100.0, "kg/dm3"),
}
SOIL_TIMEOUT_SECONDS = 60
SOIL_CSV_NAME = "soilgrids.csv"
