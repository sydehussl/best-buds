"""Where the SQLite database lives, and how to open it."""

import os
import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path

from schema import MIGRATIONS


def db_path() -> Path:
    return Path(os.environ.get("DATA_DIR", "data")) / "plants.db"


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    """Bring the database up to the newest schema, one all-or-nothing step at a time."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
        try:
            conn.executescript(f"BEGIN IMMEDIATE; {script}; PRAGMA user_version = {number}; COMMIT;")
        except sqlite3.Error:
            conn.rollback()
            raise


def record_start(version: str) -> int:
    """Log that the app started and return how many starts the database holds.

    A count that keeps rising across updates shows the data outlives the container.
    """
    with closing(connect()) as conn, conn:
        migrate(conn)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS app_starts (started_at TEXT NOT NULL, version TEXT NOT NULL)"
        )
        conn.execute(
            "INSERT INTO app_starts VALUES (?, ?)",
            (datetime.now(timezone.utc).isoformat(timespec="seconds"), version),
        )
        return conn.execute("SELECT count(*) FROM app_starts").fetchone()[0]


def add_plant(conn: sqlite3.Connection, nickname: str, water_every_days: int, **details) -> int:
    """Add a plant and return its id. `details` are other columns of the plants table."""
    allowed = {"genus", "species", "subspecies", "fertilize_every_days", "light_dli", "notes"}
    if unknown := details.keys() - allowed:
        raise ValueError(f"Unknown plant details: {', '.join(sorted(unknown))}")
    row = {"nickname": nickname.strip(), "water_every_days": water_every_days, **details}
    with conn:
        return conn.execute(
            f"INSERT INTO plants ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
            list(row.values()),
        ).lastrowid


def log_event(
    conn: sqlite3.Connection,
    plant_id: int,
    action: str,
    occurred_at: datetime | date | None = None,
    note: str | None = None,
) -> int:
    """Append an event and return its id. Pass a plain date when the time is unknown."""
    when = occurred_at or datetime.now()
    if isinstance(when, datetime):
        when = when.astimezone().replace(microsecond=0)
    with conn:
        return conn.execute(
            "INSERT INTO events (occurred_at, plant_id, action, note) VALUES (?, ?, ?, ?)",
            (when.isoformat(), plant_id, action, note),
        ).lastrowid


def undo_event(conn: sqlite3.Connection, event_id: int) -> int:
    """Cancel an event by appending an undo, so the history stays complete."""
    row = conn.execute("SELECT plant_id FROM active_events WHERE id = ?", (event_id,)).fetchone()
    if row is None:
        raise ValueError(f"No active event {event_id}")
    now = datetime.now().astimezone().replace(microsecond=0).isoformat()
    with conn:
        return conn.execute(
            "INSERT INTO events (occurred_at, plant_id, action, undoes_event_id) VALUES (?, ?, 'undo', ?)",
            (now, row[0], event_id),
        ).lastrowid
