
import os
import psycopg
from dotenv import load_dotenv

load_dotenv()

with psycopg.connect(
    host=os.getenv("PGHOST"),
    port=os.getenv("PGPORT"),
    dbname=os.getenv("PGDATABASE"),
    user=os.getenv("PGUSER"),
    password=os.getenv("PGPASSWORD"),
) as conn:
    try:
        with conn.cursor() as cur:
            # Test 1: Automatic ID generation
            cur.execute("""
                INSERT INTO satellite_observations
                    (location_id, date, ndvi, cloud_percentage, scl, image_id)
                VALUES (1, '2026-07-16', 0.555, 10.0, 4, %s)
                RETURNING id
            """, ("test_default_id",))

            print("Test 1 passed: ID =", cur.fetchone()[0])

            # Test 2: Explicit ID insertion
            cur.execute("""
                INSERT INTO satellite_observations
                    (id, location_id, date, ndvi, cloud_percentage, scl, image_id)
                VALUES (100, 1, '2026-07-17', 0.666, 5.0, 5, %s)
            """, ("test_explicit_id",))

            print("Test 2 passed: Explicit ID accepted")

            # Test 3: Another automatic ID
            cur.execute("""
                INSERT INTO satellite_observations
                    (location_id, date, ndvi, cloud_percentage, scl, image_id)
                VALUES (1, '2026-07-18', 0.777, 3.0, 5, %s)
                RETURNING id
            """, ("test_next_seq",))

            print("Test 3 passed: ID =", cur.fetchone()[0])

    except psycopg.Error as e:
        print("Test failed:", e)

    finally:
        conn.rollback()
        print("Test changes rolled back.")
