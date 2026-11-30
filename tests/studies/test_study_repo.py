import shutil
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

import today.db as db
from today.items.repo import ItemIn, get_item, insert_item, mark_done, update_item
from today.studies import repo as sr

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
DUE = datetime(2026, 12, 1, 22, 0, tzinfo=UTC)
DOMAINS = [sr.Domain("1", "Data", 28.0), sr.Domain("2", "Models", 24.0)]


def _item(conn, title="x", track_id=None):
    return insert_item(conn, ItemIn(title=title, due_at=DUE), NOW, track_id=track_id)


def _track(conn, **kw):
    args = {"key": "CERT", "name": "Some Cert", "kind": "certification"} | kw
    return sr.upsert_track(conn, NOW, **args)


def test_migration_keeps_existing_items_without_track(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    old = tmp_path / "old"
    old.mkdir()
    for f in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        if f.name < "009":
            shutil.copy(f, old / f.name)
    real = db.MIGRATIONS_DIR
    conn = db.connect(tmp_path / "t.db")
    monkeypatch.setattr(db, "MIGRATIONS_DIR", old)
    db.migrate(conn)
    conn.execute(
        "INSERT INTO items (title, due_at, created_at) VALUES ('kept', ?, ?)",
        (DUE.isoformat(), NOW.isoformat()),
    )
    monkeypatch.setattr(db, "MIGRATIONS_DIR", real)
    assert db.migrate(conn) == ["009_tracks.sql"]
    row = conn.execute("SELECT title, track_id FROM items").fetchone()
    assert (row["title"], row["track_id"]) == ("kept", None)


def test_upsert_track_is_idempotent_by_key(conn: sqlite3.Connection):
    a = _track(conn)
    b = _track(conn, name="Renamed")
    assert a.id == b.id
    assert b.name == "Renamed"
    assert len(sr.list_tracks(conn)) == 1


def test_upsert_track_replaces_domains(conn: sqlite3.Connection):
    t = _track(conn, domains=DOMAINS)
    assert [d.code for d in sr.list_domains(conn, t.id)] == ["1", "2"]
    _track(conn, domains=[sr.Domain("3", "Deploy", None)])
    assert sr.list_domains(conn, t.id) == [sr.Domain("3", "Deploy", None)]
    _track(conn, domains=[])
    assert sr.list_domains(conn, t.id) == []


def test_upsert_none_keeps_fields(conn: sqlite3.Connection):
    t = _track(conn, target_date="2027-01-08", url="https://x", status="paused", domains=DOMAINS)
    again = _track(conn)
    assert (again.target_date, again.url, again.status) == ("2027-01-08", "https://x", "paused")
    assert len(sr.list_domains(conn, t.id)) == 2


def test_empty_string_clears_url(conn: sqlite3.Connection):
    _track(conn, url="https://x", target_date="2027-01-08")
    again = _track(conn, url="", target_date="")
    assert (again.url, again.target_date) == (None, None)


def test_upsert_rejects_bad_kind(conn: sqlite3.Connection):
    with pytest.raises(ValueError):
        _track(conn, kind="podcast")
    with pytest.raises(ValueError):
        _track(conn, status="archived")
    assert sr.list_tracks(conn) == []


def test_upsert_rejects_duplicate_domain_codes_and_writes_nothing(conn: sqlite3.Connection):
    t = _track(conn, domains=DOMAINS)
    with pytest.raises(ValueError):
        _track(conn, name="Changed", domains=[sr.Domain("1", "a", None), sr.Domain("1", "b", None)])
    assert sr.get_track(conn, t.id).name == "Some Cert"
    assert len(sr.list_domains(conn, t.id)) == 2


def test_upsert_rejects_bad_target_date(conn: sqlite3.Connection):
    with pytest.raises(ValueError):
        _track(conn, target_date="08/01/2027")


def test_progress_counts_done_over_total(conn: sqlite3.Connection):
    t = _track(conn)
    first = _item(conn, "a", t.id)
    _item(conn, "b", t.id)
    _item(conn, "c", t.id)
    _item(conn, "not mine")
    mark_done(conn, first.id, NOW)
    assert sr.progress(conn, t.id) == (1, 3)


def test_progress_none_without_items(conn: sqlite3.Connection):
    assert sr.progress(conn, _track(conn).id) is None


def test_update_item_track_id_column(conn: sqlite3.Connection):
    t = _track(conn)
    item = _item(conn)
    assert update_item(conn, item.id, {"track_id": t.id}).track_id == t.id
    assert update_item(conn, item.id, {"track_id": None}).track_id is None
    assert get_item(conn, item.id).track_id is None


def test_list_tracks_orders_by_status_then_name(conn: sqlite3.Connection):
    _track(conn, key="B", name="Beta", status="done")
    _track(conn, key="A", name="Zeta")
    _track(conn, key="C", name="Alpha")
    _track(conn, key="D", name="Paused", status="paused")
    assert [t.key for t in sr.list_tracks(conn)] == ["C", "A", "D", "B"]
    assert [t.key for t in sr.list_tracks(conn, status="active")] == ["C", "A"]


def test_set_status(conn: sqlite3.Connection):
    t = _track(conn)
    assert sr.set_status(conn, t.id, "done", NOW).status == "done"
    assert sr.set_status(conn, 999, "done", NOW) is None
    with pytest.raises(ValueError):
        sr.set_status(conn, t.id, "nope", NOW)


def test_track_items_open_first_then_done(conn: sqlite3.Connection):
    t = _track(conn)
    a = _item(conn, "a", t.id)
    _item(conn, "b", t.id)
    mark_done(conn, a.id, NOW)
    assert [i.title for i in sr.track_items(conn, t.id)] == ["b", "a"]


def test_upsert_rejects_bad_key(conn: sqlite3.Connection):
    for key in ("aws mla c02 practice exam set", "", "MC!"):
        with pytest.raises(ValueError, match="key"):
            _track(conn, key=key)
    assert sr.list_tracks(conn) == []
