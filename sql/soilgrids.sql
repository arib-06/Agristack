CREATE TABLE IF NOT EXISTS soilgrids_staging (
    location TEXT NOT NULL, latitude DOUBLE PRECISION NOT NULL, longitude DOUBLE PRECISION NOT NULL,
    property TEXT NOT NULL, depth TEXT NOT NULL, prediction_layer TEXT NOT NULL,
    raw_value DOUBLE PRECISION, value DOUBLE PRECISION, unit TEXT NOT NULL, source TEXT NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL, raster_crs TEXT, resolution_x DOUBLE PRECISION,
    resolution_y DOUBLE PRECISION, nodata DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS soilgrids (
    location TEXT NOT NULL, latitude DOUBLE PRECISION NOT NULL, longitude DOUBLE PRECISION NOT NULL,
    property TEXT NOT NULL, depth TEXT NOT NULL, prediction_layer TEXT NOT NULL,
    raw_value DOUBLE PRECISION, value DOUBLE PRECISION, unit TEXT NOT NULL, source TEXT NOT NULL,
    retrieved_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (location, property, depth, prediction_layer)
);

INSERT INTO soilgrids AS target (
    location, latitude, longitude, property, depth, prediction_layer, raw_value, value, unit, source, retrieved_at
)
SELECT location, latitude, longitude, property, depth, prediction_layer, raw_value, value, unit, source, retrieved_at
FROM soilgrids_staging
ON CONFLICT (location, property, depth, prediction_layer) DO UPDATE SET
    latitude = EXCLUDED.latitude, longitude = EXCLUDED.longitude, raw_value = EXCLUDED.raw_value,
    value = EXCLUDED.value, unit = EXCLUDED.unit, source = EXCLUDED.source,
    retrieved_at = EXCLUDED.retrieved_at;
