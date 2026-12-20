import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "database" / "asset_management.db"


def get_db_connection():
    conn = sqlite3.connect(
        DB_PATH.as_uri() + "?mode=rw",
        uri=True,
        timeout=5
    )

    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")

    return conn


if __name__ == "__main__":
    conn = get_db_connection()

    try:
        rows = conn.execute(
            "SELECT * FROM Asset"
        ).fetchall()

        for row in rows:
            print(dict(row))
    finally:
        conn.close()