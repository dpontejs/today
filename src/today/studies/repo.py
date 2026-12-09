"""Storage for study tracks (feature 11): courses, certifications and books that own items. Plain SQL."""

import re
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime

from today.items.repo import Item, row_to_item, to_db

KINDS = ("course", "certification", "book")
STATUSES = ("active", "paused", "done", "dropped")
KEY_RE = re.compile(r"^[A-Z0-9_-]{1,16}$")  # short tag shown on every Today row


@dataclass(frozen=True)
class Track:
    id: int
    key: str
    name: str
    kind: str
    status: str
    target_date: str | None  # YYYY-MM-DD
    url: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Domain:
    code: str
    name: str
    weight: float | None


def _track(row: sqlite3.Row) -> Track:
    return Track(**dict(row))


def _check(
    kind: str | None,
    status: str | None,
    target_date: str | None,
    domains: list[Domain] | None,
    key: str | None = None,
) -> None:
    if key is not None and not KEY_RE.match(key):
        raise ValueError("key must be 1 to 16 of A-Z, 0-9, - or _")
    if kind is not None and kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if status is not None and status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    if target_date:
        try:
            date.fromisoformat(target_date)
        except ValueError as exc:
            raise ValueError("target_date must be YYYY-MM-DD") from exc
    if domains is not None and len({d.code for d in domains}) != len(domains):
        raise ValueError("domain codes must be unique")


def upsert_track(
    conn: sqlite3.Connection,
    now: datetime,
    *,
    key: str,
    name: str,
    kind: str,
    target_date: str | None = None,
    url: str | None = None,
    status: str | None = None,
    domains: list[Domain] | None = None,
) -> Track:
    """Create or update by `key`. On an existing track `None` keeps a field, `""` clears target_date/url and
    `domains` replaces the list (`[]` clears). Validation happens before any write."""
    _check(kind, status, target_date, domains, key)
    existing = get_track_by_key(conn, key)
    conn.execute("BEGIN IMMEDIATE")
    try:
        if existing is None:
            track_id = conn.execute(
                """INSERT INTO tracks (key, name, kind, status, target_date, url, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    key,
                    name,
                    kind,
                    status or "active",
                    target_date or None,
                    url or None,
                    to_db(now),
                    to_db(now),
                ),
            ).lastrowid
        else:
            track_id = existing.id
            conn.execute(
                """UPDATE tracks SET name = ?, kind = ?, status = ?, target_date = ?, url = ?, updated_at = ?
                   WHERE id = ?""",
                (
                    name,
                    kind,
                    status or existing.status,
                    existing.target_date if target_date is None else (target_date or None),
                    existing.url if url is None else (url or None),
                    to_db(now),
                    track_id,
                ),
            )
        if domains is not None:
            conn.execute("DELETE FROM track_domains WHERE track_id = ?", (track_id,))
            conn.executemany(
                "INSERT INTO track_domains (track_id, code, name, weight) VALUES (?, ?, ?, ?)",
                [(track_id, d.code, d.name, d.weight) for d in domains],
            )
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    track = get_track(conn, int(track_id))
    assert track is not None
    return track


def get_track(conn: sqlite3.Connection, track_id: int) -> Track | None:
    row = conn.execute("SELECT * FROM tracks WHERE id = ?", (track_id,)).fetchone()
    return _track(row) if row else None


def get_track_by_key(conn: sqlite3.Connection, key: str) -> Track | None:
    row = conn.execute("SELECT * FROM tracks WHERE key = ?", (key,)).fetchone()
    return _track(row) if row else None


def list_tracks(conn: sqlite3.Connection, status: str | None = None) -> list[Track]:
    """Active, paused, done, dropped; then by name."""
    order = "CASE status WHEN 'active' THEN 0 WHEN 'paused' THEN 1 WHEN 'done' THEN 2 ELSE 3 END, name, id"
    if status is None:
        rows = conn.execute(f"SELECT * FROM tracks ORDER BY {order}").fetchall()
    else:
        rows = conn.execute(f"SELECT * FROM tracks WHERE status = ? ORDER BY {order}", (status,)).fetchall()
    return [_track(r) for r in rows]


def list_domains(conn: sqlite3.Connection, track_id: int) -> list[Domain]:
    rows = conn.execute(
        "SELECT code, name, weight FROM track_domains WHERE track_id = ? ORDER BY code", (track_id,)
    ).fetchall()
    return [Domain(r["code"], r["name"], r["weight"]) for r in rows]


def set_status(conn: sqlite3.Connection, track_id: int, status: str, now: datetime) -> Track | None:
    _check(None, status, None, None)
    conn.execute("UPDATE tracks SET status = ?, updated_at = ? WHERE id = ?", (status, to_db(now), track_id))
    return get_track(conn, track_id)


def progress(conn: sqlite3.Connection, track_id: int) -> tuple[int, int] | None:
    """(done, total) over the track's items; None when it has none."""
    row = conn.execute(
        "SELECT COUNT(*) AS total, SUM(status = 'done') AS done FROM items WHERE track_id = ?", (track_id,)
    ).fetchone()
    return (row["done"], row["total"]) if row["total"] else None


def track_items(conn: sqlite3.Connection, track_id: int) -> list[Item]:
    """Open items by due date, then done ones by completion."""
    rows = conn.execute(
        "SELECT * FROM items WHERE track_id = ? ORDER BY status = 'done', "
        "CASE status WHEN 'done' THEN done_at ELSE due_at END, id",
        (track_id,),
    ).fetchall()
    return [row_to_item(r) for r in rows]
