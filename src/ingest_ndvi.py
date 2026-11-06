
from pathlib import Path
import pandas as pd

# Locate the project root and NDVI CSV
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CSV_PATH = PROJECT_ROOT / "data" / "raw" / "ndvi" / "ndvi.csv"

# Read the CSV
df = pd.read_csv(CSV_PATH)

# Define the columns we expect
required_columns = [
    "location",
    "date",
    "ndvi",
    "cloud_percentage",
    "SCL",
    "image_id",
]

# Validate the input structure
missing_columns = set(required_columns) - set(df.columns)

if missing_columns:
    raise ValueError(f"Missing CSV columns: {missing_columns}")

print(f"CSV loaded successfully: {len(df)} records")
print(df[required_columns].head())



import os
import psycopg
from dotenv import load_dotenv

load_dotenv()

def get_connection():
    return psycopg.connect(
        host=os.getenv("DB_HOST"),
        dbname=os.getenv("DB_NAME"),
        user=os.getenv("DB_USER"),
        password=os.getenv("DB_PASSWORD"),
        port=os.getenv("DB_PORT")
    )

if __name__ == "__main__":
    with get_connection() as conn:
        print("PostgreSQL connection successful!")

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