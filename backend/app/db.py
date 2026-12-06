"""SQLite connections.

store.db  - catalog (products, reviews, issues). Read-only, rebuilt by scripts/build_db.py.
app.db    - data the running app writes (carts). Kept separate so rebuilding the
            catalog never wipes it.
"""

import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
STORE_DB = ROOT / "data" / "store.db"
APP_DB = ROOT / "data" / "app.db"

APP_SCHEMA = """
CREATE TABLE IF NOT EXISTS cart_items (
    session_id TEXT NOT NULL,
    product_id TEXT NOT NULL,
    quantity   INTEGER NOT NULL CHECK (quantity > 0),
    PRIMARY KEY (session_id, product_id)
) WITHOUT ROWID;
"""


def _connect(target: str) -> sqlite3.Connection:
    conn = sqlite3.connect(target, uri=True, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def open_store() -> sqlite3.Connection:
    return _connect(f"{STORE_DB.as_uri()}?mode=ro")


def open_app_db() -> sqlite3.Connection:
    return _connect(APP_DB.as_uri())


def get_store():
    """FastAPI dependency: read-only catalog connection."""
    conn = open_store()
    try:
        yield conn
    finally:
        conn.close()


def get_app_db():
    """FastAPI dependency: read-write app connection."""
    conn = open_app_db()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_app_db():
    conn = _connect(APP_DB.as_uri())
    conn.executescript(APP_SCHEMA)
    conn.close()
