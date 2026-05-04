import os
import psycopg2
from psycopg2.extras import RealDictCursor

# --- Configuration ---
NEON_DATABASE_URL = os.environ.get("NEON_DATABASE_URL")
if not NEON_DATABASE_URL:
    raise RuntimeError("Missing required environment variable: NEON_DATABASE_URL")

TABLE_NAME_TO_CHECK = "users" # Change this to any table you want to test

def test_connection_and_read():
    """Test Neon connection and check if a table is empty."""
    try:
        # Establish connection
        conn = psycopg2.connect(NEON_DATABASE_URL, cursor_factory=RealDictCursor)
        cur = conn.cursor()
        
        # Execute a simple SELECT query
        query = f"SELECT * FROM {TABLE_NAME_TO_CHECK} LIMIT 1;" # Use LIMIT 1 for efficiency
        cur.execute(query)
        
        # Fetch one row
        row = cur.fetchone()
        
        if row is None:
            print("Empty data")
        else:
            print(f"Connected successfully. First row in '{TABLE_NAME_TO_CHECK}': {dict(row)}")
        
        # Clean up
        cur.close()
        conn.close()
        
    except psycopg2.Error as e:
        print(f"Database error: {e}")
        return
    except Exception as e:
        print(f"General error: {e}")
        return

if __name__ == "__main__":
    test_connection_and_read()
