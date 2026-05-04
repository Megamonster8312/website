import os
import psycopg2
from psycopg2.extras import RealDictCursor

def get_db():
    url = os.environ["NEON_DATABASE_URL"]
    return psycopg2.connect(url, cursor_factory=RealDictCursor)
