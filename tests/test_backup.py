import sqlite3

import backup
import db


def test_backup_copies_data_and_prunes(conn, tmp_path):
    dest = tmp_path / "backups"
    dest.mkdir()
    for day in ("01", "02", "03"):
        (dest / f"plants-2020-01-{day}.db").touch()

    db.add_plant(conn, "Fern", 7)
    made = backup.backup(dest, keep=2)

    rows = sqlite3.connect(made).execute("SELECT nickname FROM plants").fetchall()
    assert rows == [("Fern",)]
    assert sorted(p.name for p in dest.iterdir()) == ["plants-2020-01-03.db", made.name]


def test_backup_without_database(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert backup.backup(tmp_path, keep=2) is None
