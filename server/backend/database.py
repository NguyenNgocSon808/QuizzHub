"""SQLite initialization and migrations; the C gateway does not open SQLite."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from .common import SERVER


def init_db(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=5000")
    db.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations("
        "name TEXT PRIMARY KEY, "
        "applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
    )
    files = sorted((SERVER / "migrations").glob("[0-9]*.sql"))
    for migration in files:
        name = migration.stem
        if db.execute("SELECT 1 FROM schema_migrations WHERE name=?", (name,)).fetchone():
            continue
        if name == "001_initial" and db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'"
        ).fetchone():
            db.execute("INSERT INTO schema_migrations(name) VALUES(?)", (name,))
            continue
        if name == "002_question_explanation" and any(
            row[1] == "explanation" for row in db.execute("PRAGMA table_info(questions)")
        ):
            db.execute("INSERT INTO schema_migrations(name) VALUES(?)", (name,))
            continue
        script = migration.read_text(encoding="utf-8")
        db.executescript(
            "BEGIN IMMEDIATE;\n"
            + script
            + f"\nINSERT INTO schema_migrations(name) VALUES('{name}');\nCOMMIT;"
        )
    return db
