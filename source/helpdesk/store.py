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
    added TEXT NOT NULL,
    owner TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS tickets (
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id TEXT NOT NULL UNIQUE,
    owner TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL,
    image BLOB NOT NULL,
    sent INTEGER NOT NULL DEFAULT 0,
    created TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS ticket_events (number INTEGER NOT NULL, event TEXT NOT NULL, at TEXT NOT NULL);
"""

CREATED = "Created"
EMAILED = "Emailed"
RESOLVED = "Marked resolved"
REOPENED = "Reopened"


@dataclass(frozen=True)
class Case:
    id: str
    name: str
    image: bytes
    extraction: Extraction | None
    error: str | None


@dataclass(frozen=True)
class Ticket:
    number: int
    case_id: str
    owner: str
    title: str
    description: str
    image: bytes
    sent: bool
    history: tuple[tuple[str, str], ...]
    """Everything that happened, oldest first, as (event, UTC time)."""

    @property
    def resolved(self) -> bool:
        changes = [event for event, _ in self.history if event in (RESOLVED, REOPENED)]
        return bool(changes) and changes[-1] == RESOLVED

    @property
    def reference(self) -> str:
        return f"TKT-{self.number:05d}"


class Store:
    """Opens a connection per call, so it is safe to share between threads."""

    def __init__(self, path: Path):
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._run(lambda db: db.executescript(SCHEMA))
        # Databases made before cases belonged to someone lack the column.
        if "owner" not in [row[1] for row in self._run(lambda db: db.execute("PRAGMA table_info(cases)").fetchall())]:
            self._run(lambda db: db.execute("ALTER TABLE cases ADD COLUMN owner TEXT NOT NULL DEFAULT ''"))
        if "bill" not in [row[1] for row in self._run(lambda db: db.execute("PRAGMA table_info(tickets)").fetchall())]:
            self._run(lambda db: db.execute("ALTER TABLE tickets ADD COLUMN bill TEXT NOT NULL DEFAULT ''"))

    def _run(self, action):
        with closing(sqlite3.connect(self._path, timeout=30)) as db, db:
            return action(db)

    def get_result(self, key: str) -> dict | None:
        row = self._run(lambda db: db.execute("SELECT value FROM results WHERE key = ?", (key,)).fetchone())
        return json.loads(row[0]) if row else None

    def save_result(self, key: str, value: dict) -> None:
        text = json.dumps(value, ensure_ascii=False)
        self._run(lambda db: db.execute("INSERT OR REPLACE INTO results VALUES (?, ?)", (key, text)))

    def save_case(
        self, name: str, image: bytes, extraction: Extraction | None, error: str | None, owner: str = ""
    ) -> str:
        """Add a case. The same image from the same owner updates their existing case."""
        case_id = hashlib.sha256(owner.encode("utf-8") + image).hexdigest()[:16]
        row = (
            case_id, name, image, extraction.model_dump_json() if extraction else None, error,
            datetime.now(UTC).isoformat(), owner,
        )
        self._run(lambda db: db.execute(
            "INSERT INTO cases VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
            "name = excluded.name, extraction = excluded.extraction, error = excluded.error", row))
        return case_id

    def delete_case(self, case_id: str) -> None:
        self._run(lambda db: db.execute("DELETE FROM cases WHERE id = ?", (case_id,)))

    def list_cases(self, owner: str = "") -> list[Case]:
        rows = self._run(lambda db: db.execute(
            "SELECT id, name, image, extraction, error FROM cases WHERE owner = ? ORDER BY added DESC",
            (owner,)).fetchall())
        return [
            Case(id_, name, image, Extraction.model_validate_json(data) if data else None, error)
            for id_, name, image, data, error in rows
        ]

    def find_ticket(self, owner: str, case_id: str, bill: str = "") -> Ticket | None:
        """The owner's ticket for this case, or for the same bill uploaded as another image."""
        row = self._run(lambda db: db.execute(
            "SELECT number FROM tickets WHERE owner = ? AND (case_id = ? OR (bill != '' AND bill = ?)) "
            "ORDER BY number", (owner, case_id, bill)).fetchone())
        return next((t for t in self.list_tickets(owner) if row and t.number == row[0]), None)

    def create_ticket(
        self, case_id: str, owner: str, title: str, description: str, image: bytes, bill: str = ""
    ) -> Ticket:
        """Save a ticket. A bill has only one, so asking again returns the first."""
        if existing := self.find_ticket(owner, case_id, bill):
            return existing
        row = (case_id, owner, title, description, image, datetime.now(UTC).isoformat(), bill)
        self._run(lambda db: db.execute(
            "INSERT OR IGNORE INTO tickets (case_id, owner, title, description, image, created, bill) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)", row))
        return self.find_ticket(owner, case_id, bill)

    def mark_sent(self, number: int) -> None:
        self._run(lambda db: db.execute("UPDATE tickets SET sent = 1 WHERE number = ?", (number,)))
        self.add_event(number, EMAILED)

    def add_event(self, number: int, event: str) -> None:
        row = (number, event, datetime.now(UTC).isoformat())
        self._run(lambda db: db.execute("INSERT INTO ticket_events VALUES (?, ?, ?)", row))

    def list_tickets(self, owner: str) -> list[Ticket]:
        rows = self._run(lambda db: db.execute(
            "SELECT number, case_id, owner, title, description, image, sent, created FROM tickets "
            "WHERE owner = ? ORDER BY number DESC", (owner,)).fetchall())
        events = self._run(lambda db: db.execute(
            "SELECT number, event, at FROM ticket_events WHERE number IN "
            "(SELECT number FROM tickets WHERE owner = ?) ORDER BY rowid", (owner,)).fetchall())
        return [
            Ticket(*row[:6], bool(row[6]), ((CREATED, row[7]), *((e, at) for n, e, at in events if n == row[0])))
            for row in rows
        ]
