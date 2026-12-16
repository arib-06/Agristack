import os
from pathlib import Path

import pandas as pd
import psycopg
from dotenv import load_dotenv


load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = PROJECT_ROOT / "data" / "raw" / "ndvi" / "ndvi.csv"

REQUIRED_COLUMNS = {
    "location",
    "date",
    "ndvi",
    "cloud_percentage",
    "SCL",
    "image_id",
}


def get_connection():
    return psycopg.connect(
        host=os.getenv("DB_HOST"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        port=os.getenv("DB_PORT"),
    )


def get_location_id(conn, location_name):
    with conn.cursor() as cur:
        cur.execute(
            "SELECT id FROM locations WHERE name = %s;",
            (location_name,),
        )
        result = cur.fetchone()

    if result is None:
        raise ValueError(f"Location '{location_name}' not found in database")
    return result[0]


def insert_observations(conn, frame):
    query = """
        INSERT INTO satellite_observations
            (location_id, date, ndvi, cloud_percentage, scl, image_id)
        VALUES (%s, %s, %s, %s, %s, %s)
    """

    with conn.cursor() as cur:
        for row in frame.itertuples(index=False):
            location_id = get_location_id(conn, row.location)
            cur.execute(
                query,
                (
                    location_id,
                    row.date,
                    row.ndvi,
                    row.cloud_percentage,
                    row.SCL,
                    row.image_id,
                ),
            )


def main():
    frame = pd.read_csv(CSV_PATH)
    missing = REQUIRED_COLUMNS - set(frame.columns)
    if missing:
        raise ValueError(f"Missing CSV columns: {sorted(missing)}")

    with get_connection() as conn:
        insert_observations(conn, frame)
        conn.commit()

    print(f"Inserted {len(frame)} NDVI observations")


if __name__ == "__main__":
    main()
