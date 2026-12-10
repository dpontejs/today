"""Cards of a project's board (feature 12): backlog → doing → done, with a description and free tags.

Cards have their own table, apart from `items`: a card has no date and can never become a reminder. A card
that is created or changes column goes to the top of it, where it is seen."""

import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

from today.db import transaction
from today.jobs.repo import to_db

STAGES = ("backlog", "doing", "done")
MAX_TITLE = 500
MAX_DESCRIPTION = 5000
MAX_LINES = 100
MAX_TAG = 30
MAX_TAGS = 10
BULLET = re.compile(r"^[-*•](\s+|$)")


@dataclass(frozen=True)
class Card:
    id: int
    project_id: int
    title: str
    description: str
    stage: str
    position: int  # only the order matters: there may be gaps and negative values
    created_at: str
    updated_at: str
    stage_at: str  # when it entered the current column
    tags: tuple[str, ...] = ()


def clean_title(title: str) -> str:
    title = " ".join(title.split())
    if not 0 < len(title) <= MAX_TITLE:
        raise ValueError(f"a card title must have 1 to {MAX_TITLE} characters")
    return title


def clean_description(text: str) -> str:
    text = text.replace("\r\n", "\n").strip()
    if len(text) > MAX_DESCRIPTION:
        raise ValueError(f"a card description can have up to {MAX_DESCRIPTION} characters")
    return text


def normalize_tags(tags: Iterable[str]) -> list[str]:
    """Lowercase, without '#', each once: 'Bug' and '#bug' are the same tag."""
    cleaned = [" ".join(t.lower().replace("#", " ").replace(",", " ").split()) for t in tags]
    return list(dict.fromkeys(t for t in cleaned if t))


def clean_tags(tags: Iterable[str]) -> list[str]:
    """Normalized, within the limits of a card."""
    unique = normalize_tags(tags)
    if len(unique) > MAX_TAGS or any(len(t) > MAX_TAG for t in unique):
        raise ValueError(f"a card can have up to {MAX_TAGS} tags of up to {MAX_TAG} characters")
    return unique


def parse_lines(text: str) -> list[str]:
    """A pasted list: one card per non-empty line, without its bullet."""
    lines = [BULLET.sub("", line.strip()) for line in text.splitlines()]
    titles = [clean_title(line) for line in lines if line]
    if not 0 < len(titles) <= MAX_LINES:
        raise ValueError(f"send 1 to {MAX_LINES} cards, one per line")
    return titles


def in_days(day: date, start: date | None, end: date | None) -> bool:
    """The date filter of the board, both days included. Only `start`: that one day. Only `end`: up to it."""
    end = end or start
    if start and end and start > end:
        start, end = end, start
    return (start is None or day >= start) and (end is None or day <= end)


def check_stage(stage: str) -> None:
    if stage not in STAGES:
        raise ValueError(f"stage must be one of {', '.join(STAGES)}")


def _cards(conn: sqlite3.Connection, where: str, value: int) -> list[Card]:
    rows = conn.execute(
        f"""SELECT c.*, (SELECT group_concat(tag) FROM (SELECT tag FROM card_tags
                         WHERE card_id = c.id ORDER BY tag)) AS tags
            FROM project_cards c WHERE {where} = ?
            ORDER BY CASE stage WHEN 'backlog' THEN 0 WHEN 'doing' THEN 1 ELSE 2 END, position, id""",
        (value,),
    ).fetchall()
    return [
        Card(**{**dict(r), "tags": tuple((r["tags"] or "").split(",")) if r["tags"] else ()}) for r in rows
    ]


def list_cards(conn: sqlite3.Connection, project_id: int) -> list[Card]:
    """Backlog, doing, done; each in board order."""
    return _cards(conn, "c.project_id", project_id)


def get_card(conn: sqlite3.Connection, card_id: int) -> Card | None:
    return next(iter(_cards(conn, "c.id", card_id)), None)


def list_tags(conn: sqlite3.Connection, project_id: int) -> list[str]:
    """Tags in use on the board, the most used first."""
    rows = conn.execute(
        "SELECT tag FROM card_tags t JOIN project_cards c ON c.id = t.card_id WHERE c.project_id = ? "
        "GROUP BY tag ORDER BY COUNT(*) DESC, tag",
        (project_id,),
    ).fetchall()
    return [r["tag"] for r in rows]


def _set_tags(conn: sqlite3.Connection, card_id: int, tags: list[str]) -> None:
    conn.execute("DELETE FROM card_tags WHERE card_id = ?", (card_id,))
    conn.executemany("INSERT INTO card_tags (card_id, tag) VALUES (?, ?)", [(card_id, t) for t in tags])


@dataclass(frozen=True)
class NewCard:
    title: str
    description: str = ""
    tags: Iterable[str] = ()


def add_cards(
    conn: sqlite3.Connection,
    project_id: int,
    new: list[NewCard],
    now: datetime,
    stage: str = "backlog",
    stage_at: datetime | None = None,
) -> list[Card]:
    """Add cards to the top of the column, in the given order: all of them or none. `stage_at`: when they
    entered it, if not now."""
    check_stage(stage)
    if not 0 < len(new) <= MAX_LINES:
        raise ValueError(f"send 1 to {MAX_LINES} cards")
    clean = [(clean_title(c.title), clean_description(c.description), clean_tags(c.tags)) for c in new]
    stamp = to_db(now)
    ids = []
    with transaction(conn):
        first = conn.execute(
            "SELECT COALESCE(MIN(position), 1) FROM project_cards WHERE project_id = ? AND stage = ?",
            (project_id, stage),
        ).fetchone()[0]
        for position, (title, description, tags) in enumerate(clean, start=first - len(clean)):
            card_id = conn.execute(
                "INSERT INTO project_cards (project_id, title, description, stage, position, created_at, "
                "updated_at, stage_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (project_id, title, description, stage, position, stamp, stamp, to_db(stage_at or now)),
            ).lastrowid
            _set_tags(conn, card_id, tags)
            ids.append(card_id)
    return [c for c in list_cards(conn, project_id) if c.id in ids]


def update_card(
    conn: sqlite3.Connection,
    card_id: int,
    now: datetime,
    *,
    title: str | None = None,
    description: str | None = None,
    tags: Iterable[str] | None = None,
    stage: str | None = None,
    position: int | None = None,
    after: int | None = None,
    stage_at: datetime | None = None,
) -> Card:
    """Change only what is given; `tags` replaces them all. The place in the column is `position` (1 = top) or
    right below the card `after` (0 = top); a card that changes column without either goes to the top.
    `stage_at` is when it entered the column, if not now."""
    if position is not None and position < 1:
        raise ValueError("position starts at 1")
    if stage is not None:
        check_stage(stage)
    title = None if title is None else clean_title(title)
    description = None if description is None else clean_description(description)
    tags = None if tags is None else clean_tags(tags)
    with transaction(conn):
        card = _existing(conn, card_id)
        new_stage = stage or card.stage
        entered = to_db(stage_at) if stage_at else card.stage_at if new_stage == card.stage else to_db(now)
        conn.execute(
            "UPDATE project_cards SET title = ?, description = ?, stage = ?, updated_at = ?, stage_at = ? "
            "WHERE id = ?",
            (
                card.title if title is None else title,
                card.description if description is None else description,
                new_stage,
                to_db(now),
                entered,
                card_id,
            ),
        )
        if tags is not None:
            _set_tags(conn, card_id, tags)
        if new_stage != card.stage or position is not None or after is not None:
            _place(conn, card, new_stage, position, after)
        return _existing(conn, card_id)


def _existing(conn: sqlite3.Connection, card_id: int) -> Card:
    card = get_card(conn, card_id)
    if card is None:
        raise ValueError(f"card {card_id} not found")
    return card


def _place(
    conn: sqlite3.Connection, card: Card, stage: str, position: int | None = None, after: int | None = None
) -> None:
    column = [c.id for c in list_cards(conn, card.project_id) if c.stage == stage and c.id != card.id]
    below = column.index(after) + 1 if after in column else 0
    column.insert(below if position is None else position - 1, card.id)
    conn.executemany(
        "UPDATE project_cards SET position = ? WHERE id = ?",
        [(place, other) for place, other in enumerate(column, start=1)],
    )


def update_cards(
    conn: sqlite3.Connection,
    ids: list[int],
    now: datetime,
    *,
    stage: str | None = None,
    stage_at: datetime | None = None,
    add_tags: Iterable[str] = (),
    remove_tags: Iterable[str] = (),
) -> list[Card]:
    """The same change to several cards: all of them or none. Those that change column go to the top of it, in
    the given order."""
    ids = list(dict.fromkeys(ids))
    if not 0 < len(ids) <= MAX_LINES:
        raise ValueError(f"send 1 to {MAX_LINES} card ids")
    if stage is not None:
        check_stage(stage)
    added, removed = clean_tags(add_tags), normalize_tags(remove_tags)
    with transaction(conn):
        for card_id in reversed(ids):
            card = _existing(conn, card_id)
            new_stage = stage or card.stage
            entered = (
                to_db(stage_at) if stage_at else card.stage_at if new_stage == card.stage else to_db(now)
            )
            conn.execute(
                "UPDATE project_cards SET stage = ?, updated_at = ?, stage_at = ? WHERE id = ?",
                (new_stage, to_db(now), entered, card_id),
            )
            if added or removed:
                _set_tags(conn, card_id, clean_tags([*(t for t in card.tags if t not in removed), *added]))
            if new_stage != card.stage:
                _place(conn, card, new_stage)
        return [_existing(conn, card_id) for card_id in ids]


def delete_card(conn: sqlite3.Connection, card_id: int) -> bool:
    return conn.execute("DELETE FROM project_cards WHERE id = ?", (card_id,)).rowcount > 0
