import ee
import pandas as pd
import sys
from pathlib import Path

# Repository root
BASE_DIR = Path(__file__).resolve().parent.parent

# NDVI output directory
NDVI_DIR = BASE_DIR / "data" / "raw" / "ndvi"
NDVI_DIR.mkdir(parents=True, exist_ok=True)

# Add repository root to Python path
sys.path.insert(0, str(BASE_DIR))

from config.location import get_coordinates
from config.analysis import START_DATE, END_DATE, LOCATION


if __name__ == "__main__":

    # Initialize Google Earth Engine
    ee.Initialize(project="fiery-set-472410-j6")

    city = LOCATION

    # Convert city name into latitude and longitude
    latitude, longitude = get_coordinates(city)

    print(f"Location : {city}")
    print(f"Latitude : {latitude}")
    print(f"Longitude: {longitude}")

    # Earth Engine coordinates use [longitude, latitude]
    location = ee.Geometry.Point([longitude, latitude])

    # Load Sentinel-2 Surface Reflectance collection.
    # NDVI is calculated directly from B8 (NIR) and B4 (Red)
    # via normalizedDifference — no 0.0001 scale factor is applied
    # because we are computing a ratio, not reading a stored index.
    sentinel2 = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")

    # Filter by location and analysis date range
    sentinel2_filtered = (
        sentinel2
        .filterBounds(location)
        .filterDate(START_DATE, END_DATE)
    )

    # --- SCL quality filtering ---
    # Extract the Scene Classification Layer (SCL) value at the
    # target point so we can filter per-pixel quality server-side.
    def add_target_scl(image):
        scl_value = (
            image.select("SCL")
            .reduceRegion(
                reducer=ee.Reducer.first(),
                geometry=location,
                scale=20
            )
            .get("SCL")
        )
        return image.set("target_SCL", scl_value)

    sentinel2_with_scl = sentinel2_filtered.map(add_target_scl)

    # Retain only:
    #   4 = Vegetation
    #   5 = Bare soil
    # All other SCL classes (cloud, shadow, water, snow, etc.)
    # are rejected to ensure radiometrically clean NDVI values.
    sentinel2_clean = sentinel2_with_scl.filter(
        ee.Filter.inList("target_SCL", [4, 5])
    )

    # --- NDVI calculation ---
    def calculate_ndvi(image):
        # Normalised Difference Vegetation Index:
        #   NDVI = (B8 - B4) / (B8 + B4)
        ndvi = image.normalizedDifference(["B8", "B4"]).rename("NDVI")

        ndvi_value = ndvi.reduceRegion(
            reducer=ee.Reducer.mean(),
            geometry=location,
            scale=10,
            bestEffort=True
        ).get("NDVI")

        return ee.Feature(
            None,
            {
                "date":              image.date().format("YYYY-MM-dd"),
                "ndvi":              ndvi_value,
                "cloud_percentage":  image.get("CLOUDY_PIXEL_PERCENTAGE"),
                "SCL":               image.get("target_SCL"),
                "image_id":          image.id()
            }
        )

    ndvi_features = sentinel2_clean.map(calculate_ndvi)

    # Drop observations where NDVI could not be computed
    ndvi_features = ndvi_features.filter(ee.Filter.notNull(["ndvi"]))

    # Bring tabular result from Earth Engine into Python
    ndvi_data = ndvi_features.getInfo()

    rows = []
    for feature in ndvi_data["features"]:
        props = feature["properties"]
        rows.append({
            "location":         city,
            "date":             props["date"],
            "ndvi":             props["ndvi"],
            "cloud_percentage": props["cloud_percentage"],
            "SCL":              props["SCL"],
            "image_id":         props["image_id"]
        })

    ndvi_df = pd.DataFrame(rows)

    # Parse and sort chronologically
    ndvi_df["date"] = pd.to_datetime(ndvi_df["date"])
    ndvi_df = ndvi_df.sort_values("date").reset_index(drop=True)

    # --- Validation ---
    invalid_ndvi = ndvi_df[
        (ndvi_df["ndvi"] < -1) | (ndvi_df["ndvi"] > 1)
    ]
    if not invalid_ndvi.empty:
        print(
            f"WARNING: {len(invalid_ndvi)} NDVI value(s) outside [-1, 1]:\n"
            f"{invalid_ndvi[['date', 'ndvi']]}"
        )

    dup_dates = ndvi_df[ndvi_df.duplicated(subset=["location", "date"], keep=False)]
    if not dup_dates.empty:
        print(
            f"WARNING: duplicate location/date observations found:\n"
            f"{dup_dates[['location', 'date', 'ndvi']]}"
        )

    # Save
    output_file = NDVI_DIR / "ndvi.csv"
    ndvi_df.to_csv(output_file, index=False)

    print("\nNDVI data:")
    print(ndvi_df)
    print("\nData types:")
    print(ndvi_df.dtypes)
    print("\nMissing values:")
    print(ndvi_df.isnull().sum())
    print(f"\nSaved to: {output_file}")
