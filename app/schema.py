"""Database schema, as an ordered list of migrations.

Never edit a migration that has shipped. Add a new one to the end instead.
"""

MIGRATIONS = [
    """
    CREATE TABLE plants (
        id                   INTEGER PRIMARY KEY,
        nickname             TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (trim(nickname) <> ''),
        genus                TEXT,
        species              TEXT,
        subspecies           TEXT,
        water_every_days     INTEGER NOT NULL CHECK (water_every_days > 0),
        fertilize_every_days INTEGER CHECK (fertilize_every_days > 0),
        light_dli            REAL CHECK (light_dli >= 0),
        notes                TEXT,
        archived_on          TEXT
    );

    -- occurred_at is local time: either a full timestamp with its UTC offset, or
    -- just a date when that is all we know. Its first 10 characters are always the date.
    CREATE TABLE events (
        id              INTEGER PRIMARY KEY,
        occurred_at     TEXT NOT NULL CHECK (date(substr(occurred_at, 1, 10)) IS substr(occurred_at, 1, 10)),
        plant_id        INTEGER NOT NULL REFERENCES plants (id),
        action          TEXT NOT NULL CHECK (action IN ('water', 'skip', 'repot', 'fertilize', 'pest', 'note', 'undo')),
        note            TEXT,
        undoes_event_id INTEGER UNIQUE REFERENCES events (id),
        CHECK ((action = 'undo') = (undoes_event_id IS NOT NULL))
    );
    CREATE INDEX events_by_plant ON events (plant_id, action, occurred_at);

    CREATE TRIGGER events_no_update BEFORE UPDATE ON events
    BEGIN SELECT RAISE(ABORT, 'events are append-only, log an undo instead'); END;
    CREATE TRIGGER events_no_delete BEFORE DELETE ON events
    BEGIN SELECT RAISE(ABORT, 'events are append-only, log an undo instead'); END;

    -- What actually happened: everything except undo events and what they undo.
    CREATE VIEW active_events AS
    SELECT id, occurred_at, substr(occurred_at, 1, 10) AS occurred_on, plant_id, action, note
    FROM events
    WHERE action <> 'undo'
      AND id NOT IN (SELECT undoes_event_id FROM events WHERE undoes_event_id IS NOT NULL);
    """,
    """
    -- Left over from the placeholder page.
    DROP TABLE IF EXISTS app_starts;

    CREATE TABLE login (
        id            INTEGER PRIMARY KEY CHECK (id = 1),
        password_hash TEXT NOT NULL
    );
    CREATE TABLE login_sessions (
        token_hash TEXT PRIMARY KEY,
        expires_at REAL NOT NULL
    );
    """,
    "ALTER TABLE plants ADD COLUMN location TEXT COLLATE NOCASE",
]
