from datetime import UTC, datetime, timedelta

import pytest
from conftest import PASSPHRASE
from fastapi.testclient import TestClient

from today.app import create_app
from today.config import Settings
from today.studies import roadmap
from today.studies.roadmap import StepIn

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
PT = {"Accept-Language": "pt-BR"}


@pytest.fixture
def client(settings: Settings) -> TestClient:
    app = create_app(settings)
    app.state.clock = lambda: NOW
    c = TestClient(app, base_url="https://testserver", follow_redirects=False, headers=PT)
    c.post("/login", data={"passphrase": PASSPHRASE})
    return c


@pytest.fixture
def seeded(client: TestClient) -> TestClient:
    conn = client.app.state.conn
    e1 = [
        StepIn("esm-5", "eng", "reading", "ESM 5 Principles"),
        StepIn("ger-1", "ml", "reading", "GER 1 Landscape"),
        StepIn("cr-m0", "ml", "deliverable", "credit-risk M0", "Closes when CI is green"),
    ]
    roadmap.save_stage(conn, NOW, "E1", "Principles", 1, e1)
    roadmap.save_stage(conn, NOW, "E2", "Architecture", 2, [StepIn("fas-1", "eng", "reading", "FAS 1 Intro")])
    return client


def step(client: TestClient, key: str) -> roadmap.Step:
    return roadmap.get_step(client.app.state.conn, key)


def now_panel(html: str) -> str:
    return html.split('id="now"')[1].split("</section>")[0]


def test_roadmap_requires_session(settings: Settings):
    anonymous = TestClient(create_app(settings), base_url="https://testserver", follow_redirects=False)
    for method, path in [
        ("GET", "/studies/tracks"),
        ("POST", "/studies/steps/esm-5/done"),
        ("POST", "/studies/steps/esm-5/reopen"),
    ]:
        assert anonymous.request(method, path).headers["location"].startswith("/login"), path


def test_empty_roadmap_says_how_to_start(client: TestClient):
    html = client.get("/studies").text
    assert "Nenhum roteiro ainda" in html and 'href="/studies/tracks"' in html


def test_now_shows_the_next_step_without_dates(seeded: TestClient):
    html = seeded.get("/studies").text
    assert "ESM 5 Principles" in now_panel(html)
    assert "ATRASADO" not in html and "FAS 1 Intro" in html and "Closes when CI is green" in html


def test_completing_with_a_note_moves_on(seeded: TestClient):
    r = seeded.post("/studies/steps/esm-5/done", data={"note": "cohesion <b>"})
    assert (r.status_code, r.headers["location"]) == (303, "/studies")
    assert step(seeded, "esm-5").note_md == "cohesion <b>"
    html = seeded.get("/studies").text
    assert "GER 1 Landscape" in now_panel(html)
    assert "cohesion &lt;b&gt;" in html


def test_empty_note_is_422_and_skip_is_explicit(seeded: TestClient):
    r = seeded.post("/studies/steps/esm-5/done", data={"note": " "})
    assert r.status_code == 422 and "Escreva a fixação" in r.text
    assert step(seeded, "esm-5").done_at is None
    assert seeded.post("/studies/steps/esm-5/done", data={"skip_note": "1"}).status_code == 303
    assert step(seeded, "esm-5").done_at
    assert "SEM FIXAÇÃO" in seeded.get("/studies").text


def test_refused_note_keeps_the_text(seeded: TestClient):
    text = "x" * (roadmap.MAX_NOTE + 1)
    r = seeded.post("/studies/steps/ger-1/done", data={"note": text})
    assert r.status_code == 422 and text in r.text


def test_completing_out_of_order_returns_to_that_step(seeded: TestClient):
    r = seeded.post("/studies/steps/fas-1/done", data={"note": "trade-offs"})
    assert r.headers["location"] == "/studies#step-fas-1"
    assert "ESM 5 Principles" in now_panel(seeded.get("/studies").text)


def test_reopen_from_the_page_keeps_the_note(seeded: TestClient):
    seeded.post("/studies/steps/esm-5/done", data={"note": "cohesion"})
    assert seeded.post("/studies/steps/esm-5/reopen").status_code == 303
    assert "cohesion" in now_panel(seeded.get("/studies").text)


def test_done_today_uses_the_local_day(seeded: TestClient):
    seeded.post("/studies/steps/esm-5/done", data={"note": "x"})
    # 02:30 UTC of the 25th is still the 24th in Fortaleza; 03:30 is the next day.
    seeded.app.state.clock = lambda: datetime(2026, 12, 25, 2, 30, tzinfo=UTC)
    assert 'id="done-today"' in seeded.get("/studies").text
    seeded.app.state.clock = lambda: NOW + timedelta(hours=15, minutes=30)
    assert 'id="done-today"' not in seeded.get("/studies").text


def test_finished_roadmap_has_no_now_form(seeded: TestClient):
    for key in ("esm-5", "ger-1", "cr-m0", "fas-1"):
        seeded.post(f"/studies/steps/{key}/done", data={"note": "x"})
    html = seeded.get("/studies").text
    assert "Roteiro concluído" in html


def test_unknown_step_is_404(client: TestClient):
    assert client.post("/studies/steps/nope/done", data={"note": "x"}).status_code == 404
    assert client.post("/studies/steps/nope/reopen").status_code == 404
