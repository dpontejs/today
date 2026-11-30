"""Practice-exam attempts and the error notebook of certification tracks (feature 11, S2). Plain SQL."""

import json
import sqlite3
from dataclasses import dataclass
from datetime import date, datetime

from today.items.repo import to_db
from today.studies import repo

ERROR_TYPES = ("knowledge", "reading", "trap")
ERROR_FIELDS = ("skill", "scenario", "keywords", "chosen", "chosen_why", "correct_answer", "others_why")
MAX_TEXT = 2000


@dataclass(frozen=True)
class Attempt:
    id: int
    track_id: int
    source: str
    taken_at: str  # YYYY-MM-DD
    correct: int
    total: int
    scaled: int | None
    by_domain: dict[str, list[int]]  # code -> [correct, total]
    notes: str | None
    created_at: str


@dataclass(frozen=True)
class StudyError:
    id: int
    track_id: int
    attempt_id: int | None
    origin: str
    task: str
    domain: str
    skill: str | None
    scenario: str | None
    keywords: str | None
    chosen: str | None
    chosen_why: str | None
    correct_answer: str | None
    others_why: str | None
    error_type: str | None
    rule: str
    reviewed_at: str | None
    created_at: str


def _attempt(row: sqlite3.Row) -> Attempt:
    data = dict(row)
    return Attempt(
        **{k: v for k, v in data.items() if k != "by_domain_json"},
        by_domain=json.loads(data["by_domain_json"]),
    )


def _error(row: sqlite3.Row) -> StudyError:
    return StudyError(**dict(row))


def _certification(conn: sqlite3.Connection, track_id: int) -> set[str]:
    """The track's domain codes; raises unless it is an existing certification track."""
    track = repo.get_track(conn, track_id)
    if track is None:
        raise ValueError(f"track {track_id} not found")
    if track.kind != "certification":
        raise ValueError("attempts and errors are only kept on certification tracks")
    return {d.code for d in repo.list_domains(conn, track_id)}


def _score(correct: int, total: int, what: str) -> None:
    if total <= 0 or not 0 <= correct <= total:
        raise ValueError(f"{what}: need 0 <= correct <= total and total > 0")


def add_attempt(
    conn: sqlite3.Connection,
    now: datetime,
    *,
    track_id: int,
    source: str,
    taken_at: str,
    correct: int,
    total: int,
    by_domain: dict[str, list[int]] | None = None,
    scaled: int | None = None,
    notes: str | None = None,
) -> Attempt:
    """Insert, or update the attempt with the same `source` on this track (omitted scaled/notes are kept)."""
    codes = _certification(conn, track_id)
    source = source.strip()
    if not source:
        raise ValueError("source is required")
    try:
        day = date.fromisoformat(taken_at.strip()).isoformat()
    except ValueError as exc:
        raise ValueError("taken_at must be YYYY-MM-DD") from exc
    _score(correct, total, "attempt")
    by_domain = by_domain or {}
    for code, pair in by_domain.items():
        if code not in codes:
            raise ValueError(f"unknown domain {code!r}: the track has {sorted(codes)}")
        if len(pair) != 2:
            raise ValueError(f"domain {code}: send [correct, total]")
        _score(pair[0], pair[1], f"domain {code}")
    row = conn.execute(
        """INSERT INTO track_attempts
               (track_id, source, taken_at, correct, total, scaled, by_domain_json, notes, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON CONFLICT (track_id, source) DO UPDATE SET taken_at = excluded.taken_at,
               correct = excluded.correct, total = excluded.total, scaled = COALESCE(excluded.scaled, scaled),
               by_domain_json = excluded.by_domain_json, notes = COALESCE(excluded.notes, notes)
           RETURNING *""",
        (track_id, source, day, correct, total, scaled, json.dumps(by_domain), notes, to_db(now)),
    ).fetchone()
    return _attempt(row)


def list_attempts(conn: sqlite3.Connection, track_id: int) -> list[Attempt]:
    rows = conn.execute(
        "SELECT * FROM track_attempts WHERE track_id = ? ORDER BY taken_at, id", (track_id,)
    ).fetchall()
    return [_attempt(r) for r in rows]


def _clean(fields: dict) -> dict:
    out = {}
    for name, value in fields.items():
        if isinstance(value, str):
            value = value.replace("\r\n", "\n").strip()[:MAX_TEXT] or None
        out[name] = value
    return out


def _validate_error(conn: sqlite3.Connection, track_id: int, fields: dict) -> dict:
    """Check a full error record (after merging changes) and return it with `domain` set."""
    codes = _certification(conn, track_id)
    for required in ("origin", "task", "rule"):
        if not fields.get(required):
            raise ValueError(f"{required} is required")
    domain = fields["task"].split(".")[0]
    if codes and domain not in codes:
        raise ValueError(f"task {fields['task']!r} is outside the track's domains {sorted(codes)}")
    if fields.get("error_type") not in (None, *ERROR_TYPES):
        raise ValueError(f"error_type must be one of {', '.join(ERROR_TYPES)}")
    attempt_id = fields.get("attempt_id")
    if attempt_id is not None:
        row = conn.execute("SELECT track_id FROM track_attempts WHERE id = ?", (attempt_id,)).fetchone()
        if row is None or row["track_id"] != track_id:
            raise ValueError(f"attempt {attempt_id} does not belong to this track")
    return {**fields, "domain": domain}


def add_error(
    conn: sqlite3.Connection,
    now: datetime,
    *,
    track_id: int,
    origin: str,
    task: str,
    rule: str,
    attempt_id: int | None = None,
    error_type: str | None = None,
    **optional: str | None,
) -> StudyError:
    unknown = set(optional) - set(ERROR_FIELDS)
    if unknown:
        raise ValueError(f"unknown fields {sorted(unknown)}")
    fields = _clean({"origin": origin, "task": task, "rule": rule, **optional})
    fields = _validate_error(conn, track_id, {**fields, "attempt_id": attempt_id, "error_type": error_type})
    columns = ["track_id", *fields, "created_at"]
    values = [track_id, *fields.values(), to_db(now)]
    marks = ", ".join("?" for _ in columns)
    sql = f"INSERT INTO track_errors ({', '.join(columns)}) VALUES ({marks}) RETURNING *"
    row = conn.execute(sql, values).fetchone()
    return _error(row)


def get_error(conn: sqlite3.Connection, error_id: int) -> StudyError | None:
    row = conn.execute("SELECT * FROM track_errors WHERE id = ?", (error_id,)).fetchone()
    return _error(row) if row else None


UPDATABLE = ("origin", "task", "rule", "attempt_id", "error_type", *ERROR_FIELDS)


def update_error(conn: sqlite3.Connection, error_id: int, **changes) -> StudyError | None:
    """Change only the given fields; the merged record is validated like a new one."""
    unknown = set(changes) - set(UPDATABLE)
    if unknown:
        raise ValueError(f"cannot update {sorted(unknown)}")
    current = get_error(conn, error_id)
    if current is None:
        return None
    merged = {name: getattr(current, name) for name in UPDATABLE} | _clean(changes)
    merged = _validate_error(conn, current.track_id, merged)
    assignments = ", ".join(f"{name} = ?" for name in merged)  # names come from UPDATABLE + domain only
    conn.execute(f"UPDATE track_errors SET {assignments} WHERE id = ?", (*merged.values(), error_id))
    return get_error(conn, error_id)


def list_errors(
    conn: sqlite3.Connection, track_id: int, reviewed: bool | None = None, task: str | None = None
) -> list[StudyError]:
    where, params = ["track_id = ?"], [track_id]
    if reviewed is not None:
        where.append("reviewed_at IS NOT NULL" if reviewed else "reviewed_at IS NULL")
    if task:
        where.append("task = ?")
        params.append(task)
    rows = conn.execute(
        f"SELECT * FROM track_errors WHERE {' AND '.join(where)} ORDER BY domain, task, id", params
    ).fetchall()
    return [_error(r) for r in rows]


def set_reviewed(conn: sqlite3.Connection, error_id: int, reviewed: bool, now: datetime) -> StudyError | None:
    conn.execute(
        "UPDATE track_errors SET reviewed_at = ? WHERE id = ?", (to_db(now) if reviewed else None, error_id)
    )
    return get_error(conn, error_id)


def error_counts(conn: sqlite3.Connection, track_id: int) -> dict:
    errors = list_errors(conn, track_id)
    by_domain: dict[str, int] = {}
    by_type: dict[str, int] = {}
    for e in errors:
        by_domain[e.domain] = by_domain.get(e.domain, 0) + 1
        key = e.error_type or "unset"
        by_type[key] = by_type.get(key, 0) + 1
    return {"by_domain": by_domain, "by_type": by_type, "pending": sum(e.reviewed_at is None for e in errors)}
