"""SQLite storage for cases and saved model results."""

import hashlib
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .models import Extraction

SCHEMA = """
CREATE TABLE IF NOT EXISTS results (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS cases (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    image BLOB NOT NULL,
    extraction TEXT,
    error TEXT,
    added TEXT NOT NULL
);
"""


@dataclass(frozen=True)
class Case:
    id: str
    name: str
    image: bytes
    extraction: Extraction | None
    error: str | None


class Store:
    """Opens a connection per call, so it is safe to share between threads."""

    def __init__(self, path: Path):
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._run(lambda db: db.executescript(SCHEMA))

    def _run(self, action):
        with closing(sqlite3.connect(self._path, timeout=30)) as db, db:
            return action(db)

    def get_result(self, key: str) -> dict | None:
        row = self._run(lambda db: db.execute("SELECT value FROM results WHERE key = ?", (key,)).fetchone())
        return json.loads(row[0]) if row else None

    def save_result(self, key: str, value: dict) -> None:
        text = json.dumps(value, ensure_ascii=False)
        self._run(lambda db: db.execute("INSERT OR REPLACE INTO results VALUES (?, ?)", (key, text)))

    def save_case(self, name: str, image: bytes, extraction: Extraction | None, error: str | None) -> str:
        """Add a case. The same image updates its existing case."""
        case_id = hashlib.sha256(image).hexdigest()[:16]
        row = (
            case_id, name, image, extraction.model_dump_json() if extraction else None, error,
            datetime.now(UTC).isoformat(),
        )
        self._run(lambda db: db.execute(
            "INSERT INTO cases VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
            "name = excluded.name, extraction = excluded.extraction, error = excluded.error", row))
        return case_id

    def delete_case(self, case_id: str) -> None:
        self._run(lambda db: db.execute("DELETE FROM cases WHERE id = ?", (case_id,)))

    def list_cases(self) -> list[Case]:
        rows = self._run(lambda db: db.execute(
            "SELECT id, name, image, extraction, error FROM cases ORDER BY added DESC").fetchall())
        return [
            Case(id_, name, image, Extraction.model_validate_json(data) if data else None, error)
            for id_, name, image, data, error in rows
        ]
