import ee
import pandas as pd
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
NDVI_DIR = BASE_DIR / "data" / "raw" / "ndvi"
NDVI_DIR.mkdir(parents=True, exist_ok=True)

sys.path.insert(0, str(BASE_DIR))

from config.analysis import START_DATE, END_DATE, LOCATIONS


def fetch_ndvi_for_location(city: str, latitude: float, longitude: float) -> pd.DataFrame:
    """
    Fetch clean Sentinel-2 NDVI observations for a single point location.

    Samples the target coordinate (point-based, not district polygon).
    Collection : COPERNICUS/S2_SR_HARMONIZED
    NDVI       : normalizedDifference(B8, B4) — computed from reflectance;
                 no 0.0001 scale factor applied.
    Quality    : only SCL 4 (Vegetation) and SCL 5 (Bare soil) retained.

    When multiple Sentinel-2 tiles cover the same point on the same date
    (overlapping orbits), NDVI is averaged across those granules. The
    per-granule records will be preservable in the Day 6 database layer.

    Returns columns: location, date, ndvi, cloud_percentage, SCL, image_id
    """
    print(f"Fetching NDVI for {city}...")

    location_point = ee.Geometry.Point([longitude, latitude])

    sentinel2 = ee.ImageCollection("COPERNICUS/S2_SR_HARMONIZED")
    sentinel2_filtered = (
        sentinel2
        .filterBounds(location_point)
        .filterDate(START_DATE, END_DATE)
    )

    # Extract SCL at the target point so quality filtering is pixel-accurate.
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

    sentinel2_clean = (
        sentinel2_filtered
        .map(add_target_scl)
        .filter(ee.Filter.inList("target_SCL", [4, 5]))
    )

    def calculate_ndvi(image):
        ndvi = image.normalizedDifference(["B8", "B4"]).rename("NDVI")
        ndvi_value = ndvi.reduceRegion(
            reducer=ee.Reducer.mean(),
            geometry=location_point,
            scale=10,
            bestEffort=True
        ).get("NDVI")
        return ee.Feature(None, {
            "date":             image.date().format("YYYY-MM-dd"),
            "ndvi":             ndvi_value,
            "cloud_percentage": image.get("CLOUDY_PIXEL_PERCENTAGE"),
            "SCL":              image.get("target_SCL"),
            "image_id":         image.id()
        })

    ndvi_features = (
        sentinel2_clean
        .map(calculate_ndvi)
        .filter(ee.Filter.notNull(["ndvi"]))
    )

    rows = []
    for feature in ndvi_features.getInfo()["features"]:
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
        print(f"  WARNING: no clean observations found for {city}.")
        return df

    df["date"] = pd.to_datetime(df["date"])
    df = df.sort_values("date").reset_index(drop=True)

    # Reject physically impossible values before any aggregation.
    invalid = df[(df["ndvi"] < -1) | (df["ndvi"] > 1)]
    if not invalid.empty:
        raise ValueError(
            f"{city}: {len(invalid)} NDVI value(s) outside [-1, 1]:\n"
            f"{invalid[['date', 'ndvi']]}"
        )

    # Multiple granules can cover the same point on the same date when
    # Sentinel-2 orbital tracks overlap. Average NDVI across same-day
    # granules; keep the first image_id as a reference.
    dups = df[df.duplicated(subset=["location", "date"], keep=False)]
    if not dups.empty:
        print(f"  {city}: {len(dups)} rows from overlapping tiles on "
              f"{dups['date'].nunique()} date(s) — averaging per date.")
        df = (
            df.groupby(["location", "date"], as_index=False)
            .agg({
                "ndvi":             "mean",
                "cloud_percentage": "mean",
                "SCL":              "first",
                "image_id":         "first"
            })
        )
        df = df.sort_values("date").reset_index(drop=True)

    print(f"  {city}: {len(df)} observation(s), "
          f"{df['date'].min().date()} → {df['date'].max().date()}")
    return df


if __name__ == "__main__":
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

    ndvi_df = (
        pd.concat(all_ndvi, ignore_index=True)
        .sort_values(["location", "date"])
        .reset_index(drop=True)
    )

    output_file = NDVI_DIR / "ndvi.csv"
    ndvi_df.to_csv(output_file, index=False)
    print(f"Saved {len(ndvi_df)} NDVI rows to {output_file}")
