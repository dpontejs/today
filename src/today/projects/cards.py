"""Cards of a project's board (feature 12): noticed (inbox) → next, in priority order → done.

Cards have their own table, apart from `items`: a card has no date and can never become a reminder."""

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from today.db import transaction
from today.jobs.repo import to_db

STAGES = ("inbox", "next", "done")
MAX_BODY = 500
MAX_LINES = 100
BULLET = re.compile(r"^[-*•](\s+|$)")


@dataclass(frozen=True)
class Card:
    id: int
    project_id: int
    body: str
    stage: str
    position: int  # only the order matters: deleting or moving a card leaves gaps
    created_at: str
    updated_at: str


def _check_body(body: str) -> str:
    body = body.strip()
    if not 0 < len(body) <= MAX_BODY:
        raise ValueError(f"a card must have 1 to {MAX_BODY} characters")
    return body


def _check_stage(stage: str) -> None:
    if stage not in STAGES:
        raise ValueError(f"stage must be one of {', '.join(STAGES)}")


def parse_lines(text: str) -> list[str]:
    """A pasted list: one card per non-empty line, without its bullet."""
    lines = [BULLET.sub("", line.strip()) for line in text.splitlines()]
    bodies = [_check_body(line) for line in lines if line]
    if not 0 < len(bodies) <= MAX_LINES:
        raise ValueError(f"send 1 to {MAX_LINES} cards, one per line")
    return bodies


def list_cards(conn: sqlite3.Connection, project_id: int) -> list[Card]:
    """Inbox, next, done; each in board order."""
    rows = conn.execute(
        "SELECT * FROM project_cards WHERE project_id = ? "
        "ORDER BY CASE stage WHEN 'inbox' THEN 0 WHEN 'next' THEN 1 ELSE 2 END, position, id",
        (project_id,),
    ).fetchall()
    return [Card(**dict(r)) for r in rows]


def get_card(conn: sqlite3.Connection, card_id: int) -> Card | None:
    row = conn.execute("SELECT * FROM project_cards WHERE id = ?", (card_id,)).fetchone()
    return Card(**dict(row)) if row else None


def add_cards(
    conn: sqlite3.Connection, project_id: int, bodies: list[str], now: datetime, stage: str = "inbox"
) -> list[Card]:
    """Add cards (from `parse_lines`) to the end of the stage."""
    _check_stage(stage)
    stamp = to_db(now)
    with transaction(conn):
        last = conn.execute(
            "SELECT COALESCE(MAX(position), 0) FROM project_cards WHERE project_id = ? AND stage = ?",
            (project_id, stage),
        ).fetchone()[0]
        ids = [
            conn.execute(
                "INSERT INTO project_cards (project_id, body, stage, position, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (project_id, body, stage, position, stamp, stamp),
            ).lastrowid
            for position, body in enumerate(bodies, start=last + 1)
        ]
    return [c for c in list_cards(conn, project_id) if c.id in ids]


def _place(conn: sqlite3.Connection, card: Card, stage: str, position: int | None) -> None:
    """Put the card at a place of the stage (1 = first, None = last) and renumber the stage."""
    ids = [c.id for c in list_cards(conn, card.project_id) if c.stage == stage and c.id != card.id]
    ids.insert(len(ids) if position is None else position - 1, card.id)
    conn.executemany(
        "UPDATE project_cards SET position = ? WHERE id = ?", [(n, i) for n, i in enumerate(ids, start=1)]
    )


def update_card(
    conn: sqlite3.Connection,
    card_id: int,
    now: datetime,
    *,
    body: str | None = None,
    stage: str | None = None,
    position: int | None = None,
) -> Card:
    """Change only what is given. `position` is the place in the stage (1 = first); a card that changes stage
    without it goes to the end."""
    if position is not None and position < 1:
        raise ValueError("position starts at 1")
    if stage is not None:
        _check_stage(stage)
    if body is not None:
        body = _check_body(body)
    with transaction(conn):
        card = get_card(conn, card_id)
        if card is None:
            raise ValueError(f"card {card_id} not found")
        new_stage = stage or card.stage
        conn.execute(
            "UPDATE project_cards SET body = ?, stage = ?, updated_at = ? WHERE id = ?",
            (body or card.body, new_stage, to_db(now), card_id),
        )
        if new_stage != card.stage or position is not None:
            _place(conn, card, new_stage, position)
        updated = get_card(conn, card_id)
    assert updated is not None
    return updated


def move_up(conn: sqlite3.Connection, card_id: int) -> None:
    """Swap with the previous card of the stage; the first one stays."""
    with transaction(conn):
        card = get_card(conn, card_id)
        if card is None:
            return
        ids = [c.id for c in list_cards(conn, card.project_id) if c.stage == card.stage]
        _place(conn, card, card.stage, max(ids.index(card_id), 1))


def delete_card(conn: sqlite3.Connection, card_id: int) -> bool:
    return conn.execute("DELETE FROM project_cards WHERE id = ?", (card_id,)).rowcount > 0
