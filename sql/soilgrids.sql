CREATE TABLE IF NOT EXISTS soilgrids_staging (
    location TEXT NOT NULL, latitude DOUBLE PRECISION NOT NULL, longitude DOUBLE PRECISION NOT NULL,
    property TEXT NOT NULL, depth TEXT NOT NULL, prediction_layer TEXT NOT NULL,
    raw_value DOUBLE PRECISION, value DOUBLE PRECISION, unit TEXT NOT NULL, source TEXT NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL, sample_method TEXT NOT NULL,
    distance_to_source_m DOUBLE PRECISION, data_status TEXT NOT NULL,
    source_pixel_row INTEGER, source_pixel_col INTEGER,
    raster_crs TEXT, resolution_x DOUBLE PRECISION,
    resolution_y DOUBLE PRECISION, nodata DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS soilgrids (
    location TEXT NOT NULL, latitude DOUBLE PRECISION NOT NULL, longitude DOUBLE PRECISION NOT NULL,
    property TEXT NOT NULL, depth TEXT NOT NULL, prediction_layer TEXT NOT NULL,
    raw_value DOUBLE PRECISION, value DOUBLE PRECISION, unit TEXT NOT NULL, source TEXT NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL, sample_method TEXT NOT NULL,
    distance_to_source_m DOUBLE PRECISION, data_status TEXT NOT NULL,
    source_pixel_row INTEGER, source_pixel_col INTEGER,
    PRIMARY KEY (location, property, depth, prediction_layer)
);

-- Step 1: Load CSV into staging (run manually after python src/soil.py)
-- COPY soilgrids_staging FROM '/path/to/soilgrids.csv' WITH (FORMAT csv, HEADER true);

-- Step 2: Upsert staging data into production table (idempotent)
INSERT INTO soilgrids AS target (
    location, latitude, longitude, property, depth, prediction_layer, raw_value, value, unit, source,
    retrieved_at, sample_method, distance_to_source_m, data_status,
    source_pixel_row, source_pixel_col
)
SELECT location, latitude, longitude, property, depth, prediction_layer, raw_value, value, unit, source,
       retrieved_at, sample_method, distance_to_source_m, data_status,
       source_pixel_row, source_pixel_col
FROM soilgrids_staging
ON CONFLICT (location, property, depth, prediction_layer) DO UPDATE SET
    latitude = EXCLUDED.latitude, longitude = EXCLUDED.longitude, raw_value = EXCLUDED.raw_value,
    value = EXCLUDED.value, unit = EXCLUDED.unit, source = EXCLUDED.source,
    retrieved_at = EXCLUDED.retrieved_at, sample_method = EXCLUDED.sample_method,
    distance_to_source_m = EXCLUDED.distance_to_source_m, data_status = EXCLUDED.data_status,
    source_pixel_row = EXCLUDED.source_pixel_row, source_pixel_col = EXCLUDED.source_pixel_col;
