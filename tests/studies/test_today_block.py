import re
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from conftest import PASSPHRASE
from fastapi.testclient import TestClient

from today.app import create_app
from today.config import Settings
from today.items.repo import ItemIn, insert_item
from today.items.today import build_today
from today.studies import repo as sr

NOW = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)  # Tue 10 Nov, 09:00 in Fortaleza


@pytest.fixture
def app(settings: Settings):
    app = create_app(settings)
    app.state.clock = lambda: NOW
    return app


@pytest.fixture
def db(app) -> sqlite3.Connection:
    return app.state.conn


@pytest.fixture
def client(app) -> TestClient:
    c = TestClient(app, base_url="https://testserver", follow_redirects=False)
    c.post("/login", data={"passphrase": PASSPHRASE})
    return c


@pytest.fixture
def track(db):
    return sr.upsert_track(db, NOW, key="CERT", name="Some Cert", kind="certification")


def add(db, title, due_at, track_id=None):
    return insert_item(db, ItemIn(title=title, due_at=due_at), NOW, track_id=track_id)


def section(html: str, heading_id: str) -> str:
    """The <section> whose heading has this id, or '' when absent."""
    for chunk in re.findall(r"<section.*?</section>", html, flags=re.S):
        if f'id="{heading_id}"' in chunk:
            return chunk
    return ""


def test_today_page_moves_track_items_to_study_block(client, db, track):
    add(db, "Pay rent", NOW + timedelta(hours=1))
    add(db, "Study chapter", NOW + timedelta(hours=2), track.id)
    add(db, "Late lab", NOW - timedelta(days=1), track.id)
    add(db, "Mock exam", NOW + timedelta(days=2), track.id)

    html = client.get("/").text

    assert "Pay rent" in section(html, "h-today")
    assert "Study chapter" not in section(html, "h-today")
    assert "Mock exam" not in section(html, "h-next")
    assert section(html, "h-late") == ""
    study = section(html, "h-study")
    for title in ("Study chapter", "Late lab", "Mock exam"):
        assert title in study
    assert "CERT" in study


def test_next_item_ignores_track_items(db, track):
    add(db, "Study first", NOW + timedelta(hours=1), track.id)
    later = add(db, "Errand", NOW + timedelta(hours=3))
    assert (
        build_today(db, NOW, db and __import__("zoneinfo").ZoneInfo("America/Fortaleza")).next_item_id
        == later.id
    )


def test_calendar_still_lists_track_items(client, db, track):
    add(db, "Study chapter", NOW + timedelta(hours=2), track.id)
    assert "Study chapter" in client.get("/calendar").text


def test_done_study_row_keeps_tag(client, db, track):
    item = add(db, "Study chapter", NOW + timedelta(hours=2), track.id)
    row = client.post(f"/items/{item.id}/done").text
    assert "is-checked" in row
    assert "CERT" in row


def test_study_block_hidden_without_track_items(client, db):
    add(db, "Pay rent", NOW + timedelta(hours=1))
    assert section(client.get("/").text, "h-study") == ""


def test_done_study_item_stays_in_study_block_after_reload(client, db, track):
    item = add(db, "Study chapter", NOW + timedelta(hours=2), track.id)
    client.post(f"/items/{item.id}/done")
    html = client.get("/").text
    assert "Study chapter" not in section(html, "h-today")
    assert "Study chapter" in section(html, "h-study")
