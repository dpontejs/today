"""The study roadmap (feature 13): stages with ordered steps, without dates. A step is closed with a note in
my own words, or by skipping it on purpose. Steps are not `items`: they have a place in a sequence, not a
time."""

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from today.db import transaction
from today.items.repo import to_db

LANES = ("eng", "ml")
KINDS = ("reading", "course", "review", "deliverable")
STAGE_KEY_RE = re.compile(r"^[A-Z0-9-]{1,16}$")
STEP_KEY_RE = re.compile(r"^[a-z0-9-]{1,60}$")  # also the file name of the exported note
MAX_TITLE = 200
MAX_DETAIL = 2000
MAX_NOTE = 20_000
MAX_STEPS = 100


@dataclass(frozen=True)
class StepIn:
    key: str
    lane: str
    kind: str
    title: str
    detail: str = ""


@dataclass(frozen=True)
class Stage:
    key: str
    title: str
    position: int
    done: int
    total: int


@dataclass(frozen=True)
class Step:
    key: str
    stage_key: str
    position: int
    lane: str
    kind: str
    title: str
    detail: str
    note_md: str  # empty on a done step: the note was skipped
    done_at: str | None
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class NoteFile:
    path: str
    content: str


def _check_stage(key: str, title: str, steps: list[StepIn]) -> None:
    if not STAGE_KEY_RE.match(key):
        raise ValueError("a stage key must be 1 to 16 of A-Z, 0-9 or -")
    if not 0 < len(title.strip()) <= MAX_TITLE:
        raise ValueError(f"a stage title must have 1 to {MAX_TITLE} characters")
    if not 0 < len(steps) <= MAX_STEPS:
        raise ValueError(f"a stage must have 1 to {MAX_STEPS} steps")
    if len({s.key for s in steps}) != len(steps):
        raise ValueError("step keys must be unique")
    for s in steps:
        if not STEP_KEY_RE.match(s.key):
            raise ValueError(f"step key {s.key!r} must be 1 to 60 of a-z, 0-9 or -")
        if s.lane not in LANES:
            raise ValueError(f"{s.key}: lane must be one of {', '.join(LANES)}")
        if s.kind not in KINDS:
            raise ValueError(f"{s.key}: kind must be one of {', '.join(KINDS)}")
        if not 0 < len(s.title.strip()) <= MAX_TITLE:
            raise ValueError(f"{s.key}: a title must have 1 to {MAX_TITLE} characters")
        if len(s.detail) > MAX_DETAIL:
            raise ValueError(f"{s.key}: a detail can have up to {MAX_DETAIL} characters")


def save_stage(
    conn: sqlite3.Connection, now: datetime, key: str, title: str, position: int, steps: list[StepIn]
) -> None:
    """Create or replace a stage: `steps` is the whole stage, in order. Progress and notes are never touched,
    and a step that has either cannot be dropped by leaving it out."""
    _check_stage(key, title, steps)
    with transaction(conn):
        conn.execute(
            """INSERT INTO roadmap_stages (key, title, position) VALUES (?, ?, ?)
               ON CONFLICT (key) DO UPDATE SET title = excluded.title, position = excluded.position""",
            (key, title.strip(), position),
        )
        sent = {s.key for s in steps}
        missing = [s for s in list_steps(conn, key) if s.key not in sent]
        if kept := [s.key for s in missing if s.done_at or s.note_md]:
            raise ValueError(f"steps with progress or a note cannot be removed: {', '.join(kept)}")
        conn.executemany("DELETE FROM roadmap_steps WHERE key = ?", [(s.key,) for s in missing])
        for index, s in enumerate(steps, start=1):
            conn.execute(
                """INSERT INTO roadmap_steps
                       (key, stage_key, position, lane, kind, title, detail, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (key) DO UPDATE SET
                       stage_key = excluded.stage_key, position = excluded.position, lane = excluded.lane,
                       kind = excluded.kind, title = excluded.title, detail = excluded.detail,
                       updated_at = excluded.updated_at
                   WHERE (stage_key, position, lane, kind, title, detail) IS NOT
                         (excluded.stage_key, excluded.position, excluded.lane, excluded.kind,
                          excluded.title, excluded.detail)""",
                (
                    s.key,
                    key,
                    index,
                    s.lane,
                    s.kind,
                    s.title.strip(),
                    s.detail.strip(),
                    to_db(now),
                    to_db(now),
                ),
            )


def list_stages(conn: sqlite3.Connection) -> list[Stage]:
    rows = conn.execute(
        """SELECT g.key, g.title, g.position, COUNT(s.done_at) AS done, COUNT(s.key) AS total
           FROM roadmap_stages g LEFT JOIN roadmap_steps s ON s.stage_key = g.key
           GROUP BY g.key ORDER BY g.position, g.key"""
    ).fetchall()
    return [Stage(**dict(r)) for r in rows]


def list_steps(conn: sqlite3.Connection, stage_key: str | None = None) -> list[Step]:
    """The whole sequence, or one stage of it, in order."""
    rows = conn.execute(
        """SELECT s.* FROM roadmap_steps s JOIN roadmap_stages g ON g.key = s.stage_key
           WHERE ? IS NULL OR s.stage_key = ? ORDER BY g.position, g.key, s.position""",
        (stage_key, stage_key),
    ).fetchall()
    return [Step(**dict(r)) for r in rows]


def get_step(conn: sqlite3.Connection, key: str) -> Step | None:
    row = conn.execute("SELECT * FROM roadmap_steps WHERE key = ?", (key,)).fetchone()
    return Step(**dict(row)) if row else None


def next_step(conn: sqlite3.Connection) -> Step | None:
    """The first open step of the sequence."""
    return next((s for s in list_steps(conn) if s.done_at is None), None)


def complete(
    conn: sqlite3.Connection, now: datetime, key: str, *, note: str = "", skip_note: bool = False
) -> Step | None:
    """Close a step with its note. On a done step a new note replaces the old one and the date stays. Skipping
    never erases a note."""
    note = note.replace("\r\n", "\n").strip()
    if not note and not skip_note:
        raise ValueError("write a note or skip it explicitly (skip_note)")
    if len(note) > MAX_NOTE:
        raise ValueError(f"a note can have up to {MAX_NOTE} characters")
    conn.execute(
        """UPDATE roadmap_steps SET done_at = COALESCE(done_at, ?), updated_at = ?,
                  note_md = CASE WHEN ? = '' THEN note_md ELSE ? END WHERE key = ?""",
        (to_db(now), to_db(now), note, note, key),
    )
    return get_step(conn, key)


def reopen(conn: sqlite3.Connection, now: datetime, key: str) -> Step | None:
    """Undo the completion. The note stays."""
    conn.execute("UPDATE roadmap_steps SET done_at = NULL, updated_at = ? WHERE key = ?", (to_db(now), key))
    return get_step(conn, key)


def export_notes(conn: sqlite3.Connection, stage_key: str | None = None) -> list[NoteFile]:
    """One markdown file per written note, in roadmap order."""
    titles = {g.key: g.title for g in list_stages(conn)}
    return [
        NoteFile(
            path=f"notas/{s.stage_key}/{s.key}.md",
            content=f"# {s.title}\n\n> {s.stage_key} — {titles[s.stage_key]} · {s.lane} · {s.kind}\n\n"
            f"{s.note_md}\n",
        )
        for s in list_steps(conn, stage_key)
        if s.note_md
    ]
