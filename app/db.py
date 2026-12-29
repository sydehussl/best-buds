"""Where the SQLite database lives, and how to open it."""

import os
import sqlite3
from collections.abc import Iterable
from datetime import date, datetime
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


PLANT_DETAILS = {"genus", "species", "subspecies", "fertilize_every_days", "light_dli", "location", "notes"}


def _plant_row(nickname: str, water_every_days: int, details: dict) -> dict:
    if unknown := details.keys() - PLANT_DETAILS:
        raise ValueError(f"Unknown plant details: {', '.join(sorted(unknown))}")
    return {"nickname": nickname.strip(), "water_every_days": water_every_days, **details}


def add_plant(conn: sqlite3.Connection, nickname: str, water_every_days: int, **details) -> int:
    """Add a plant and return its id. `details` are the columns in PLANT_DETAILS."""
    row = _plant_row(nickname, water_every_days, details)
    with conn:
        return conn.execute(
            f"INSERT INTO plants ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
            list(row.values()),
        ).lastrowid


def update_plant(conn: sqlite3.Connection, plant_id: int, nickname: str, water_every_days: int, **details) -> None:
    row = _plant_row(nickname, water_every_days, details)
    with conn:
        conn.execute(
            f"UPDATE plants SET {', '.join(f'{column} = ?' for column in row)} WHERE id = ?",
            [*row.values(), plant_id],
        )


def set_archived(conn: sqlite3.Connection, plant_id: int, archived: bool) -> None:
    """Hide a plant without losing its history, or bring it back."""
    with conn:
        conn.execute(
            "UPDATE plants SET archived_on = ? WHERE id = ?",
            (date.today().isoformat() if archived else None, plant_id),
        )


def get_locations(conn: sqlite3.Connection) -> list[str]:
    """Every location in use. Together these are the levels of the location factor."""
    return [
        row[0]
        for row in conn.execute(
            "SELECT location FROM plants WHERE location IS NOT NULL GROUP BY location ORDER BY location"
        )
    ]


def match_location(conn: sqlite3.Connection, name: str) -> str | None:
    """Tidy a typed location, reusing the existing spelling so "kitchen" and "Kitchen" stay one place."""
    name = " ".join(name.split())
    return next((known for known in get_locations(conn) if known.lower() == name.lower()), name) or None


def get_plants(conn: sqlite3.Connection) -> list[dict]:
    cursor = conn.execute("SELECT * FROM plants ORDER BY nickname COLLATE NOCASE")
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row)) for row in cursor]


def log_events(
    conn: sqlite3.Connection,
    plant_id: int,
    actions: Iterable[str],
    occurred_at: datetime | date | None = None,
    note: str | None = None,
) -> list[int]:
    """Append one event per action, all or none, and return their ids.

    Pass a plain date when the time is unknown.
    """
    when = occurred_at or datetime.now()
    if isinstance(when, datetime):
        when = when.astimezone().replace(microsecond=0)
    with conn:
        return [
            conn.execute(
                "INSERT INTO events (occurred_at, plant_id, action, note) VALUES (?, ?, ?, ?)",
                (when.isoformat(), plant_id, action, note),
            ).lastrowid
            for action in actions
        ]


def log_event(conn: sqlite3.Connection, plant_id: int, action: str, *args, **kwargs) -> int:
    """Append one event and return its id. Takes the same options as log_events."""
    return log_events(conn, plant_id, [action], *args, **kwargs)[0]


def find_events(
    conn: sqlite3.Connection, search: str = "", action: str = "", location: str = "", limit: int = 200
) -> tuple[list[sqlite3.Row], int]:
    """Newest events that match every filter, and how many match in total.

    Every word in `search` has to appear somewhere in the plant's names, its location or the note.
    """
    where, values = ["1"], []
    if action:
        where.append("action = ?")
        values.append(action)
    if location:
        where.append("location = ?")
        values.append(location)
    for word in search.split():
        where.append(
            "instr(lower(concat_ws(' ', nickname, genus, species, subspecies, location, note)), lower(?)) > 0"
        )
        values.append(word)
    source = (
        "FROM (SELECT e.id, e.occurred_at, e.occurred_on, e.action, e.note, e.plant_id,"
        " p.nickname, p.genus, p.species, p.subspecies, p.location"
        " FROM active_events e JOIN plants p ON p.id = e.plant_id)"
        f" WHERE {' AND '.join(where)}"
    )
    cursor = conn.cursor()
    cursor.row_factory = sqlite3.Row
    rows = cursor.execute(f"SELECT * {source} ORDER BY occurred_on DESC, id DESC LIMIT ?", [*values, limit]).fetchall()
    return rows, conn.execute(f"SELECT count(*) {source}", values).fetchone()[0]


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
