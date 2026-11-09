
from pathlib import Path
import pandas as pd
import os
import psycopg
from dotenv import load_dotenv


# 1 Loaded environment variables
load_dotenv()


# 2. Locate and read ndvi csv route
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = PROJECT_ROOT / "data" / "raw" / "ndvi" / "ndvi.csv"

df = pd.read_csv(CSV_PATH)


# 3. Validate CSV columns
required_columns = [
    "location",
    "date",
    "ndvi",
    "cloud_percentage",
    "SCL",
    "image_id",
]

missing_columns = set(required_columns) - set(df.columns)

if missing_columns:
    raise ValueError(f"Missing CSV columns: {missing_columns}")

print(f"CSV loaded successfully: {len(df)} records")


# 4. Establish PostgreSQL connection
def get_connection():
    return psycopg.connect(
        host=os.getenv("DB_HOST"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        port=os.getenv("DB_PORT")
    )


# 5. Retrieve location ID
def get_location_id(conn, location_name):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id
            FROM locations
            WHERE name = %s;
            """,
            (location_name,)
        )

        result = cur.fetchone()

    if result is None:
        raise ValueError(
            f"Location '{location_name}' not found in database"
        )

    return result[0]


# 6. Execute record preparation
if __name__ == "__main__":

    with get_connection() as conn:

        print("PostgreSQL connection successful!")

        for index, row in df.iterrows():

            location_id = get_location_id(conn, row["location"])

            record = (
                location_id,
                row["date"],
                row["ndvi"],
                row["cloud_percentage"],
                row["SCL"],
                row["image_id"]
            )
            for index, row in df.iterrows():

    location_id = get_location_id(conn, row["location"])

    record = (
        location_id,
        row["date"],
        row["ndvi"],
        row["cloud_percentage"],
        row["SCL"],
        row["image_id"]
    )

    # Executing the Insert query
    with conn.cursor() as cur:
        cur.execute(insert_query, record)

    print(f"Record {index + 1}:")
    print(record)
    print("+++++++++++++++")

            print(f"Record {index + 1}:")
            print(record)
            print("////////////")
