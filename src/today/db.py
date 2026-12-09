"""SQLite connection and versioned SQL migrations (ADR 0002)."""

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


class PerThreadConnection(threading.local):
    """What the app uses as its connection: each thread that touches it gets its own.

    Requests run in worker threads. Sharing one `sqlite3.Connection` among them mixes up statements, results
    and transactions. `threading.local` runs `__init__` again, with the same arguments, in each new thread."""

    def __init__(self, path: Path) -> None:
        self._conn = connect(path)

    def __getattr__(self, name: str):
        return getattr(self._conn, name)


@contextmanager
def transaction(conn: sqlite3.Connection) -> Iterator[None]:
    """All or nothing, and the only writer from its first read on (IMMEDIATE): for read-then-write steps."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def migrate(conn: sqlite3.Connection) -> list[str]:
    """Apply pending migrations in name order, each in its own transaction. Returns the names applied."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_version (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    done = {row["name"] for row in conn.execute("SELECT name FROM schema_version")}
    applied = []
    for file in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if file.name in done:
            continue
        conn.execute("BEGIN")
        try:
            for statement in file.read_text().split(";"):
                if statement.strip():
                    conn.execute(statement)
            conn.execute(
                "INSERT INTO schema_version (name, applied_at) VALUES (?, ?)",
                (file.name, datetime.now(UTC).isoformat()),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        applied.append(file.name)
    return applied
