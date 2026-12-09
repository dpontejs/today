"""Cards of a project's board (feature 12): noticed (inbox) → next, in priority order → done.

Cards have their own table, apart from `items`: a card has no date and can never become a reminder."""

import re
import sqlite3
from dataclasses import dataclass
from datetime import datetime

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
    last = conn.execute(
        "SELECT COALESCE(MAX(position), 0) FROM project_cards WHERE project_id = ? AND stage = ?",
        (project_id, stage),
    ).fetchone()[0]
    stamp = to_db(now)
    values = [(project_id, b, stage, last + i, stamp, stamp) for i, b in enumerate(bodies, start=1)]
    rows = conn.execute(  # one statement: all the cards or none
        "INSERT INTO project_cards (project_id, body, stage, position, created_at, updated_at) VALUES "
        + ", ".join(["(?, ?, ?, ?, ?, ?)"] * len(values))
        + " RETURNING *",
        [v for row in values for v in row],
    ).fetchall()
    return sorted((Card(**dict(r)) for r in rows), key=lambda c: c.position)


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
    card = get_card(conn, card_id)
    if card is None:
        raise ValueError(f"card {card_id} not found")
    if position is not None and position < 1:
        raise ValueError("position starts at 1")
    body = card.body if body is None else _check_body(body)
    stage = stage or card.stage
    _check_stage(stage)
    conn.execute(
        "UPDATE project_cards SET body = ?, stage = ?, updated_at = ? WHERE id = ?",
        (body, stage, to_db(now), card_id),
    )
    if stage != card.stage or position is not None:
        others = [c.id for c in list_cards(conn, card.project_id) if c.stage == stage and c.id != card_id]
        others.insert(len(others) if position is None else position - 1, card_id)
        conn.executemany(
            "UPDATE project_cards SET position = ? WHERE id = ?",
            [(place, other_id) for place, other_id in enumerate(others, start=1)],
        )
    updated = get_card(conn, card_id)
    assert updated is not None
    return updated


def move_up(conn: sqlite3.Connection, card: Card, now: datetime) -> None:
    """Swap with the previous card of the stage; the first one stays."""
    ids = [c.id for c in list_cards(conn, card.project_id) if c.stage == card.stage]
    update_card(conn, card.id, now, position=max(ids.index(card.id), 1))


def delete_card(conn: sqlite3.Connection, card_id: int) -> bool:
    return conn.execute("DELETE FROM project_cards WHERE id = ?", (card_id,)).rowcount > 0
