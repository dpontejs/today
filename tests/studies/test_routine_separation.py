import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from conftest import PASSPHRASE
from fastapi.testclient import TestClient

from today.app import create_app
from today.config import Settings
from today.items.repo import ItemIn, get_item, insert_item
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


def test_today_page_has_no_study_items(client, db, track):
    add(db, "Pay rent", NOW + timedelta(hours=3))
    add(db, "Study late", NOW - timedelta(days=1), track.id)
    add(db, "Study today", NOW + timedelta(hours=2), track.id)
    add(db, "Study next", NOW + timedelta(days=2), track.id)
    done = add(db, "Study done", NOW + timedelta(hours=1), track.id)
    client.post(f"/items/{done.id}/done")

    html = client.get("/").text

    assert "Pay rent" in html
    assert "pill-next" in html  # the first routine item is the next one, even with an earlier study item
    assert "Study " not in html


def test_calendar_ignores_study_items(client, db, track):
    add(db, "Pay rent", NOW + timedelta(hours=1))
    add(db, "Study chapter", NOW + timedelta(hours=2), track.id)
    html = client.get("/calendar").text
    assert "Pay rent" in html
    assert "Study chapter" not in html


def test_study_item_completed_and_reopened_from_track_page(client, db, track):
    item = add(db, "Study chapter", NOW + timedelta(hours=2), track.id)
    page = f"/studies/{track.id}"
    assert f'hx-post="/items/{item.id}/done"' in client.get(page).text

    done = client.post(f"/items/{item.id}/done")
    assert done.headers["HX-Trigger-After-Swap"] == "study-changed"  # refreshes the bars and lists
    assert get_item(db, item.id).status == "done"
    html = client.get(page).text
    assert "1/1" in html and f'hx-post="/items/{item.id}/reopen"' in html

    client.post(f"/items/{item.id}/reopen")
    assert get_item(db, item.id).status == "open"


def test_routine_item_does_not_trigger_study_refresh(client, db):
    item = add(db, "Pay rent", NOW + timedelta(hours=1))
    assert "HX-Trigger-After-Swap" not in client.post(f"/items/{item.id}/done").headers
