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

from config.analysis import START_DATE, END_DATE, LOCATIONS


def fetch_ndvi_for_location(city: str, latitude: float, longitude: float) -> pd.DataFrame:
    """
    Fetch clean Sentinel-2 NDVI observations for a single location.

    Collection : COPERNICUS/S2_SR_HARMONIZED
    NDVI       : normalizedDifference(B8, B4) — ratio computed from
                 reflectance values; no 0.0001 scale factor applied.
    Quality    : only SCL classes 4 (Vegetation) and 5 (Bare soil)
                 are retained; all cloud/shadow/water classes rejected.

    Returns a DataFrame with columns:
        location, date, ndvi, cloud_percentage, SCL, image_id
    sorted chronologically.
    """
    print(f"\n--- {city} ---")
    print(f"Latitude : {latitude}")
    print(f"Longitude: {longitude}")

    # Earth Engine uses [longitude, latitude]
    location_point = ee.Geometry.Point([longitude, latitude])

    sentinel2 = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")

    sentinel2_filtered = (
        sentinel2
        .filterBounds(location_point)
        .filterDate(START_DATE, END_DATE)
    )

    # Attach per-point SCL to each image so we can filter server-side
    def add_target_scl(image):
        scl_value = (
            image.select("SCL")
            .reduceRegion(
                reducer=ee.Reducer.first(),
                geometry=location_point,
                scale=20
            )
            .get("SCL")
        )
        return image.set("target_SCL", scl_value)

    sentinel2_with_scl = sentinel2_filtered.map(add_target_scl)

    # Keep only Vegetation (4) and Bare soil (5)
    sentinel2_clean = sentinel2_with_scl.filter(
        ee.Filter.inList("target_SCL", [4, 5])
    )

    def calculate_ndvi(image):
        # NDVI = (B8 - B4) / (B8 + B4)
        ndvi = image.normalizedDifference(["B8", "B4"]).rename("NDVI")

        ndvi_value = ndvi.reduceRegion(
            reducer=ee.Reducer.mean(),
            geometry=location_point,
            scale=10,
            bestEffort=True
        ).get("NDVI")

        return ee.Feature(
            None,
            {
                "date":             image.date().format("YYYY-MM-dd"),
                "ndvi":             ndvi_value,
                "cloud_percentage": image.get("CLOUDY_PIXEL_PERCENTAGE"),
                "SCL":              image.get("target_SCL"),
                "image_id":         image.id()
            }
        )

    ndvi_features = sentinel2_clean.map(calculate_ndvi)
    ndvi_features = ndvi_features.filter(ee.Filter.notNull(["ndvi"]))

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

    df = pd.DataFrame(rows)

    if df.empty:
        print(f"  WARNING: no clean NDVI observations found for {city}")
        return df

    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)

    # --- NDVI range check ---
    invalid = df[(df["ndvi"] < -1) | (df["ndvi"] > 1)]
    if not invalid.empty:
        print(
            f"  WARNING: {len(invalid)} NDVI value(s) outside [-1, 1]:\n"
            f"  {invalid[['date', 'ndvi']].to_string()}"
        )

    # --- Duplicate location/date resolution ---
    # Sentinel-2 has overlapping orbital tiles; multiple granules can
    # cover the same point on the same date.  Each granule produces a
    # separate row with a different image_id.  We resolve these by
    # taking the mean NDVI across same-day granules, which averages out
    # minor tile-edge radiometric differences.  cloud_percentage and SCL
    # are also averaged/aggregated (first SCL, mean cloud).
    dups = df[df.duplicated(subset=["location", "date"], keep=False)]
    if not dups.empty:
        print(
            f"  INFO: {len(dups)} rows share a location/date "
            f"(overlapping Sentinel-2 tiles) — resolving by mean NDVI per date."
        )
        print(f"  {dups[['location', 'date', 'ndvi', 'image_id']].to_string()}")
        df = (
            df.groupby(["location", "date"], as_index=False)
            .agg({
                "ndvi":             "mean",
                "cloud_percentage": "mean",
                "SCL":              "first",   # all same-date rows have same SCL class
                "image_id":         "first"    # keep first granule id as reference
            })
        )
        df = df.sort_values("date").reset_index(drop=True)
        print(f"  After resolution: {len(df)} unique date(s).")

    print(f"  Observations : {len(df)}")
    print(f"  Date range   : {df['date'].min().date()} → {df['date'].max().date()}")
    print(df[["location", "date", "ndvi", "SCL"]].to_string(index=False))

    return df


if __name__ == "__main__":

    # Initialize Google Earth Engine
    ee.Initialize(project="fiery-set-472410-j6")

    all_ndvi = []

    for loc in LOCATIONS:
        df = fetch_ndvi_for_location(
            city=loc["name"],
            latitude=loc["latitude"],
            longitude=loc["longitude"]
        )
        if not df.empty:
            all_ndvi.append(df)

    if not all_ndvi:
        raise RuntimeError("No NDVI data returned for any location.")

    # Combine all locations into one file
    ndvi_df = pd.concat(all_ndvi, ignore_index=True)
    ndvi_df = ndvi_df.sort_values(["location", "date"]).reset_index(drop=True)

    output_file = NDVI_DIR / "ndvi.csv"
    ndvi_df.to_csv(output_file, index=False)

    print(f"\n=== Combined NDVI output ===")
    print(f"Total rows  : {len(ndvi_df)}")
    print(f"Locations   : {sorted(ndvi_df['location'].unique())}")
    print(f"Missing vals: {ndvi_df.isnull().sum().to_dict()}")
    print(f"Saved to    : {output_file}")
