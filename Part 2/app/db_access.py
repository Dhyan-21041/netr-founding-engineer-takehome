"""SQLite connection for application paths that must never write the database."""
import sqlite3
from pathlib import Path


def connect_read_only(db_path):
    # as_uri escapes spaces, ? and # in paths instead of treating them as URI options.
    uri = Path(db_path).resolve().as_uri() + '?mode=ro'
    conn = sqlite3.connect(uri, uri=True)
    try:
        conn.execute('PRAGMA query_only = ON')
    except Exception:
        conn.close()
        raise
    return conn
