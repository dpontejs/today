import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
from conftest import PASSPHRASE
from fastapi.testclient import TestClient

from today.app import create_app
from today.config import Settings
from today.items.repo import ItemIn, insert_item, mark_done
from today.studies import repo as sr

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
PT = {"Accept-Language": "pt-BR"}


@pytest.fixture
def client(settings: Settings) -> TestClient:
    app = create_app(settings)
    app.state.clock = lambda: NOW
    c = TestClient(app, base_url="https://testserver", follow_redirects=False, headers=PT)
    c.post("/login", data={"passphrase": PASSPHRASE})
    return c


def db(client: TestClient) -> sqlite3.Connection:
    return client.app.state.conn


def make_track(client, **kw):
    args = {"key": "CERT", "name": "Some Cert", "kind": "certification"} | kw
    return sr.upsert_track(db(client), NOW, **args)


def test_studies_require_session(settings: Settings):
    anonymous = TestClient(create_app(settings), base_url="https://testserver", follow_redirects=False)
    for method, path in [
        ("GET", "/studies"),
        ("POST", "/studies"),
        ("GET", "/studies/1"),
        ("POST", "/studies/1/status"),
    ]:
        assert anonymous.request(method, path).status_code in (302, 303), path


def test_create_track_redirects(client: TestClient):
    r = client.post(
        "/studies",
        data={"name": "Some Cert", "kind": "certification", "key": "cert", "target_date": "2027-01-08"},
    )
    assert r.status_code == 303
    track = sr.get_track_by_key(db(client), "CERT")
    assert r.headers["location"] == f"/studies/{track.id}"
    assert track.target_date == "2027-01-08"


def test_create_duplicate_key_is_422(client: TestClient):
    make_track(client)
    r = client.post("/studies", data={"name": "Other", "kind": "book", "key": "CERT"})
    assert r.status_code == 422
    assert 'role="alert"' in r.text
    assert sr.get_track_by_key(db(client), "CERT").name == "Some Cert"


def test_create_invalid_fields_is_422(client: TestClient):
    for data in (
        {"name": "", "kind": "book", "key": "B"},
        {"name": "X", "kind": "podcast", "key": "B"},
        {"name": "X", "kind": "book", "key": ""},
        {"name": "X", "kind": "book", "key": "B", "target_date": "08/01/2027"},
    ):
        assert client.post("/studies", data=data).status_code == 422, data
    assert sr.list_tracks(db(client)) == []


def test_bad_status_is_422(client: TestClient):
    t = make_track(client)
    assert client.post(f"/studies/{t.id}/status", data={"status": "archived"}).status_code == 422
    r = client.post(f"/studies/{t.id}/status", data={"status": "paused"})
    assert r.status_code == 303
    assert sr.get_track(db(client), t.id).status == "paused"


def test_unknown_track_is_404(client: TestClient):
    assert client.get("/studies/999").status_code == 404
    assert client.post("/studies/999/status", data={"status": "done"}).status_code == 404


def test_detail_shows_progress_and_domains(client: TestClient):
    t = make_track(client, target_date="2027-01-08", domains=[sr.Domain("1", "Data Preparation", 28.0)])
    due = NOW + timedelta(days=1)
    a = insert_item(db(client), ItemIn(title="Read guide", due_at=due), NOW, track_id=t.id)
    insert_item(db(client), ItemIn(title="Mock exam", due_at=due), NOW, track_id=t.id)
    mark_done(db(client), a.id, NOW)

    html = client.get(f"/studies/{t.id}").text

    assert "1/2" in html
    assert "Data Preparation" in html and "28" in html
    assert "Read guide" in html and "Mock exam" in html
    assert "39" in html  # days left: 2026-11-30 → 2027-01-08


def test_list_shows_dash_without_items(client: TestClient):
    make_track(client)
    assert "—" in client.get("/studies/tracks").text


def test_past_target_date_renders(client: TestClient):
    t = make_track(client, target_date="2026-11-01")
    r = client.get(f"/studies/{t.id}")
    assert r.status_code == 200
    assert "ENCERRADA" in r.text


def test_dropped_tracks_are_folded_apart(client: TestClient):
    make_track(client, key="LIVE", name="Live track")
    make_track(client, key="OLD", name="Old track", status="dropped")
    main_list, rest = client.get("/studies/tracks").text.split('id="study-tracks"')[1].split("</ol>", 1)
    assert "Live track" in main_list and "Old track" not in main_list
    assert "ABANDONADAS (1)" in rest and "Old track" in rest
