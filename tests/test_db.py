import sqlite3
from datetime import date, datetime

import pytest

import db
import schema


def test_migrate_upgrades_the_placeholder_database_and_can_rerun(tmp_path, monkeypatch):
    """The Pi already has a database from the placeholder app, with only app_starts in it."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    old = db.connect()
    old.execute("CREATE TABLE app_starts (started_at TEXT NOT NULL, version TEXT NOT NULL)")
    old.execute("INSERT INTO app_starts VALUES ('2026-12-28', 'old')")
    old.commit()

    db.migrate(old)
    db.add_plant(old, "Fern", 7)
    db.migrate(old)
    assert old.execute("PRAGMA user_version").fetchone()[0] == len(schema.MIGRATIONS)
    assert [plant["nickname"] for plant in db.get_plants(old)] == ["Fern"]
    old.close()


def test_failed_migration_changes_nothing(conn, monkeypatch):
    broken = "CREATE TABLE extra (x); CREATE TABLE plants (x)"
    monkeypatch.setattr(db, "MIGRATIONS", [*schema.MIGRATIONS, broken])
    with pytest.raises(sqlite3.OperationalError):
        db.migrate(conn)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == len(schema.MIGRATIONS)
    assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'extra'").fetchone()


def test_events_are_append_only(conn):
    plant = db.add_plant(conn, "Fern", 7)
    event = db.log_event(conn, plant, "water")
    for sql in ("DELETE FROM events", "UPDATE events SET note = 'x'"):
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute(sql)
    db.undo_event(conn, event)
    assert conn.execute("SELECT count(*) FROM events").fetchone()[0] == 2
    assert conn.execute("SELECT count(*) FROM active_events").fetchone()[0] == 0
    with pytest.raises(ValueError):
        db.undo_event(conn, event)


def test_event_times(conn):
    plant = db.add_plant(conn, "Fern", 7)
    db.log_event(conn, plant, "water", date(2026, 5, 1))
    db.log_event(conn, plant, "water", datetime(2026, 5, 9, 23, 30))
    rows = conn.execute("SELECT occurred_at, occurred_on FROM active_events ORDER BY id").fetchall()
    assert rows[0] == ("2026-05-01", "2026-05-01")
    assert rows[1][0].startswith("2026-05-09T23:30:00") and rows[1][1] == "2026-05-09"


def test_bad_rows_are_refused(conn):
    plant = db.add_plant(conn, "Fern", 7)
    with pytest.raises(sqlite3.IntegrityError):
        db.add_plant(conn, "fern", 7)  # same nickname, different case
    with pytest.raises(sqlite3.IntegrityError):
        db.add_plant(conn, "Cactus", 0)
    with pytest.raises(ValueError):
        db.add_plant(conn, "Cactus", 20, colour="green")
    with pytest.raises(sqlite3.IntegrityError):
        db.log_event(conn, plant, "sing")
    with pytest.raises(sqlite3.IntegrityError):
        db.log_event(conn, plant + 1, "water")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO events (occurred_at, plant_id, action) VALUES ('5/1/2026', ?, 'water')", (plant,))


def test_edit_and_archive_plant(conn):
    plant = db.add_plant(conn, "Fern", 7, genus="Nephrolepis")
    db.update_plant(conn, plant, " Fernie ", 9, genus=None, light_dli=4.5)
    row = db.get_plants(conn)[0]
    assert (row["nickname"], row["water_every_days"], row["genus"], row["light_dli"]) == ("Fernie", 9, None, 4.5)
    db.set_archived(conn, plant, True)
    assert db.get_plants(conn)[0]["archived_on"]
    db.set_archived(conn, plant, False)
    assert db.get_plants(conn)[0]["archived_on"] is None


def test_locations_keep_one_spelling(conn):
    db.add_plant(conn, "Fern", 7, location="Living room")
    db.add_plant(conn, "Cactus", 20)
    assert db.match_location(conn, " living  ROOM ") == "Living room"
    assert db.match_location(conn, "Bedroom") == "Bedroom"
    assert db.match_location(conn, "  ") is None
    assert db.get_locations(conn) == ["Living room"]


def test_log_events_saves_all_or_none(conn):
    plant = db.add_plant(conn, "Fern", 7)
    assert len(db.log_events(conn, plant, ["water", "pest"], date(2026, 5, 1), "BTI")) == 2
    with pytest.raises(sqlite3.IntegrityError):
        db.log_events(conn, plant, ["water", "sing"])
    assert conn.execute("SELECT count(*) FROM events").fetchone()[0] == 2


def test_find_events(conn):
    fern = db.add_plant(conn, "Fern", 7, genus="Nephrolepis", location="Kitchen")
    cactus = db.add_plant(conn, "Spike", 20, location="Office")
    db.log_event(conn, fern, "water", date(2026, 5, 1))
    db.log_event(conn, cactus, "water", date(2026, 5, 3))
    db.log_event(conn, fern, "pest", date(2026, 5, 2), "50% neem")
    db.undo_event(conn, db.log_event(conn, fern, "repot", date(2026, 5, 4)))

    def found(**filters):
        rows, total = db.find_events(conn, **filters)
        return [(row["nickname"], row["action"]) for row in rows], total

    assert found() == ([("Spike", "water"), ("Fern", "pest"), ("Fern", "water")], 3)
    assert found(limit=1) == ([("Spike", "water")], 3)
    assert found(search="NEPHRO kitchen") == ([("Fern", "pest"), ("Fern", "water")], 2)
    assert found(search="50%") == ([("Fern", "pest")], 1)
    assert found(search="fern", action="water") == ([("Fern", "water")], 1)
    assert found(location="Office") == ([("Spike", "water")], 1)
    assert found(search="orchid") == ([], 0)
