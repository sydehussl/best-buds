from contextlib import closing

import pytest

import db


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    with closing(db.connect()) as conn:
        db.migrate(conn)
        yield conn
