"""Where the SQLite database lives, and how to open it."""

import os
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path


def db_path() -> Path:
    return Path(os.environ.get("DATA_DIR", "data")) / "plants.db"


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def record_start(version: str) -> int:
    """Log that the app started and return how many starts the database holds.

    A count that keeps rising across updates shows the data outlives the container.
    """
    with closing(connect()) as conn, conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS app_starts (started_at TEXT NOT NULL, version TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO app_starts VALUES (?, ?)",
            (datetime.now(timezone.utc).isoformat(timespec="seconds"), version),
        )
        return conn.execute("SELECT count(*) FROM app_starts").fetchone()[0]
