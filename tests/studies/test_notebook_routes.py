import sqlite3
from datetime import UTC, datetime

import pytest
from conftest import PASSPHRASE
from fastapi.testclient import TestClient

from today.app import create_app
from today.config import Settings
from today.studies import notebook as nb
from today.studies import repo as sr

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
PT = {"Accept-Language": "pt-BR"}
DOMAINS = [sr.Domain(c, f"Domain {c}", 25.0) for c in ("1", "2", "3", "4")]


@pytest.fixture
def client(settings: Settings) -> TestClient:
    app = create_app(settings)
    app.state.clock = lambda: NOW
    c = TestClient(app, base_url="https://testserver", follow_redirects=False, headers=PT)
    c.post("/login", data={"passphrase": PASSPHRASE})
    return c


def db(client: TestClient) -> sqlite3.Connection:
    return client.app.state.conn


@pytest.fixture
def cert(client) -> int:
    return sr.upsert_track(
        db(client), NOW, key="CERT", name="Some Cert", kind="certification", domains=DOMAINS
    ).id


def post_attempt(client, tid, **kw):
    data = {"source": "Diagnostic", "taken_at": "2026-11-26", "correct": "12", "total": "20"} | kw
    return client.post(f"/studies/{tid}/attempts", data=data)


def test_attempt_form_creates_and_shows_percentages(client, cert):
    r = post_attempt(client, cert, d_1="1/5", d_3="5/5")
    assert r.status_code == 303 and r.headers["location"] == f"/studies/{cert}"
    html = client.get(f"/studies/{cert}").text
    assert "SIMULADOS" in html
    assert "Diagnostic" in html and "12/20" in html and "60%" in html
    assert "20%" in html and "100%" in html


def test_attempt_form_skips_blank_domains(client, cert):
    post_attempt(client, cert, d_1="1/5", d_2="", d_3="  ")
    (a,) = nb.list_attempts(db(client), cert)
    assert a.by_domain == {"1": [1, 5]}


def test_invalid_attempt_is_422(client, cert):
    for kw in ({"correct": "25"}, {"d_1": "6/5"}, {"d_1": "abc"}, {"taken_at": "ontem"}, {"source": ""}):
        r = post_attempt(client, cert, **kw)
        assert r.status_code == 422, kw
        assert 'role="alert"' in r.text
    assert nb.list_attempts(db(client), cert) == []


def test_add_error_form_and_grouping(client, cert):
    for task in ("4.2", "1.1", "4.3"):
        r = client.post(
            f"/studies/{cert}/errors", data={"origin": "Diagnostic", "task": task, "rule": f"rule {task}"}
        )
        assert r.status_code == 303
    html = client.get(f"/studies/{cert}").text
    assert "CADERNO DE ERROS" in html
    assert html.index("rule 1.1") < html.index("rule 4.2") < html.index("rule 4.3")
    assert "Domain 4" in html


def test_invalid_error_is_422(client, cert):
    r = client.post(f"/studies/{cert}/errors", data={"origin": "Diagnostic", "task": "9.9", "rule": "x"})
    assert r.status_code == 422 and 'role="alert"' in r.text


def test_pending_filter(client, cert):
    a = nb.add_error(db(client), NOW, track_id=cert, origin="D", task="4.2", rule="reviewed rule")
    nb.add_error(db(client), NOW, track_id=cert, origin="D", task="1.1", rule="pending rule")
    nb.set_reviewed(db(client), a.id, True, NOW)
    html = client.get(f"/studies/{cert}?pending=1").text
    assert "pending rule" in html and "reviewed rule" not in html
    both = client.get(f"/studies/{cert}").text
    assert "pending rule" in both and "reviewed rule" in both


def test_toggle_reviewed(client, cert):
    e = nb.add_error(db(client), NOW, track_id=cert, origin="D", task="4.2", rule="r")
    r = client.post(f"/studies/{cert}/errors/{e.id}/reviewed", data={"pending": "1"})
    assert r.status_code == 303 and r.headers["location"] == f"/studies/{cert}?pending=1"
    assert nb.get_error(db(client), e.id).reviewed_at is not None
    client.post(f"/studies/{cert}/errors/{e.id}/reviewed")
    assert nb.get_error(db(client), e.id).reviewed_at is None


def test_error_of_other_track_is_404(client, cert):
    other = sr.upsert_track(db(client), NOW, key="OTHER", name="Other", kind="certification").id
    e = nb.add_error(db(client), NOW, track_id=other, origin="D", task="1", rule="r")
    assert client.post(f"/studies/{cert}/errors/{e.id}/reviewed").status_code == 404
    assert client.post(f"/studies/{cert}/errors/999/reviewed").status_code == 404


def test_error_text_is_escaped(client, cert):
    nb.add_error(db(client), NOW, track_id=cert, origin="D", task="1.1", rule="<script>alert(1)</script>")
    html = client.get(f"/studies/{cert}").text
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_course_track_has_no_notebook(client):
    course = sr.upsert_track(db(client), NOW, key="COURSE", name="A Course", kind="course").id
    html = client.get(f"/studies/{course}").text
    assert "CADERNO DE ERROS" not in html and "SIMULADOS" not in html
    assert post_attempt(client, course).status_code == 422


def test_error_details_show_every_stored_field(client, cert):
    nb.add_error(
        db(client), NOW, track_id=cert, origin="D", task="4.2", rule="r",
        skill="4.2.6", keywords="lowest cost, interruptions",
    )  # fmt: skip
    nb.add_error(
        db(client), NOW, track_id=cert, origin="D", task="4.3", rule="r2", chosen_why="sounded cheaper"
    )
    html = client.get(f"/studies/{cert}").text
    for text in ("4.2.6", "lowest cost, interruptions", "sounded cheaper"):
        assert text in html


def test_attempt_form_says_same_name_updates(client, cert):
    assert "mesmo nome atualiza" in client.get(f"/studies/{cert}").text
