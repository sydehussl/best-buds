"""Copy the live database to BACKUP_DIR and drop old copies. Safe while the app runs."""

import os
import sqlite3
import sys
from contextlib import closing
from datetime import date
from pathlib import Path

import db


def backup(dest_dir: Path, keep: int) -> Path | None:
    source = db.db_path()
    if not source.exists():
        return None
    dest = dest_dir / f"plants-{date.today().isoformat()}.db"
    partial = dest.with_suffix(".partial")
    partial.unlink(missing_ok=True)
    with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(partial)) as out:
        src.backup(out)
        # A backup should be one self-contained file, without WAL side files.
        out.execute("PRAGMA journal_mode = DELETE")
        result = out.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        partial.unlink()
        raise RuntimeError(f"backup failed its integrity check: {result}")
    partial.replace(dest)
    for old in sorted(dest_dir.glob("plants-*.db"))[:-keep]:
        old.unlink()
    return dest


if __name__ == "__main__":
    keep = int(os.environ.get("BACKUP_KEEP", "14"))
    if keep < 1:
        sys.exit("BACKUP_KEEP must be at least 1")
    made = backup(Path(os.environ.get("BACKUP_DIR", "backups")), keep)
    print(f"Backed up to {made}" if made else "No database yet, nothing to back up")
