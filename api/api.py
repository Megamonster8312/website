# api/api.py
import os
import psycopg2
from psycopg2.extras import RealDictCursor
from flask import Flask, jsonify

# --- Configuration ---
NEON_DATABASE_URL = os.environ.get("NEON_DATABASE_URL")
if not NEON_DATABASE_URL:
    raise RuntimeError("Missing required environment variable: NEON_DATABASE_URL")

# --- Flask App Setup ---
app = Flask(__name__)

# --- Test Route ---
@app.route('/test-db') # Accessible at https://your-app.vercel.app/test-db
def test_connection_and_read():
    """Test Neon connection and check if a table is empty."""
    try:
        # Establish connection
        conn = psycopg2.connect(NEON_DATABASE_URL, cursor_factory=RealDictCursor)
        cur = conn.cursor()
        
        # Execute a simple SELECT query
        TABLE_NAME_TO_CHECK = "users" # Or whatever table you want to check
        query = f"SELECT * FROM {TABLE_NAME_TO_CHECK} LIMIT 1;"
        cur.execute(query)
        
        # Fetch one row
        row = cur.fetchone()
        
        cur.close()
        conn.close() # Always close the connection

        if row is None:
            result = {"status": "success", "message": "Empty data"}
        else:
            result = {"status": "success", "message": f"Found data in '{TABLE_NAME_TO_CHECK}'", "first_row_preview": dict(row)}
        
        return jsonify(result)
        
    except psycopg2.Error as e:
        error_msg = f"Database error: {e}"
        print(error_msg) # Logs the error
        return jsonify({"status": "error", "message": error_msg}), 500
    except Exception as e:
        error_msg = f"General error: {e}"
        print(error_msg) # Logs the error
        return jsonify({"status": "error", "message": error_msg}), 500

# --- CRITICAL: Expose the Flask app for Vercel ---
# This line MUST be present and at the top level of the file
application = app

# Optional local run block
if __name__ == '__main__':
    app.run(debug=True)
