import sqlite3

import backup
import db


def test_backup_copies_data_and_prunes(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "data"))
    dest = tmp_path / "backups"
    dest.mkdir()
    for day in ("01", "02", "03"):
        (dest / f"plants-2020-01-{day}.db").touch()

    assert db.record_start("a") == 1
    assert db.record_start("b") == 2
    made = backup.backup(dest, keep=2)

    rows = sqlite3.connect(made).execute("SELECT version FROM app_starts").fetchall()
    assert rows == [("a",), ("b",)]
    assert sorted(p.name for p in dest.iterdir()) == ["plants-2020-01-03.db", made.name]


def test_backup_without_database(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    assert backup.backup(tmp_path, keep=2) is None
