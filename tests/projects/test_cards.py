import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

import pytest
from conftest import PASSPHRASE
from fastapi.testclient import TestClient

from today.app import create_app
from today.config import Settings
from today.projects import cards
from today.projects import repo as pr

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
PT = {"Accept-Language": "pt-BR"}


class NoAnalyst:
    def complete(self, **_):
        raise AssertionError("a project without an idea must not be evaluated")


@pytest.fixture
def client(settings: Settings) -> TestClient:
    app = create_app(settings)
    app.state.clock = lambda: NOW
    app.state.analyst = NoAnalyst()
    c = TestClient(app, base_url="https://testserver", follow_redirects=False, headers=PT)
    c.post("/login", data={"passphrase": PASSPHRASE})
    return c


@pytest.fixture
def db(client: TestClient) -> sqlite3.Connection:
    return client.app.state.conn


@pytest.fixture
def board(client: TestClient) -> str:
    """URL of a project created with only a name."""
    return client.post("/projects", data={"name": "Pathotech"}).headers["location"]


def stage(db: sqlite3.Connection, name: str, project_id: int = 1) -> list[str]:
    return [c.body for c in cards.list_cards(db, project_id) if c.stage == name]


def test_project_with_only_a_name_is_active_and_not_evaluated(client, db, board):
    project = pr.get_project(db, 1)
    assert (project.name, project.status, project.evaluation) == ("Pathotech", "active", None)
    html = client.get(board).text
    assert "ANOTADO" in html and "PRÓXIMOS" in html and "FEITO" in html
    assert "Avaliação pendente" not in html  # nothing was asked to the analyst


def test_evaluating_without_an_idea_is_422(client, board):
    assert client.post(f"{board}/evaluate", data={"idea_md": " "}).status_code == 422


def test_pasted_list_becomes_one_card_per_line(client, db, board):
    lines = [
        "- Arena dos 3 provedores",
        "",
        "* Chave de API",
        "• Histórico",
        "  sem marcador ",
        "-",
        "-5% de custo",
    ]
    pasted = "\r\n".join(lines)
    response = client.post(f"{board}/cards", data={"text": pasted})
    assert response.status_code == 303 and response.headers["location"] == board
    assert stage(db, "inbox") == [
        "Arena dos 3 provedores",
        "Chave de API",
        "Histórico",
        "sem marcador",
        "-5% de custo",
    ]


@pytest.mark.parametrize("text", ["  \n ", "ok\n" + "x" * 501, "a\n" * 101])
def test_bad_line_keeps_draft_and_creates_nothing(client, db, board, text):
    response = client.post(f"{board}/cards", data={"text": text})
    assert response.status_code == 422
    assert text.strip() in response.text
    assert cards.list_cards(db, 1) == []


def test_moved_card_goes_to_end_of_stage(client, db, board):
    client.post(f"{board}/cards", data={"text": "a\nb\nc"})
    for card_id in (3, 1):
        assert client.post(f"{board}/cards/{card_id}/move", data={"stage": "next"}).status_code == 303
    assert (stage(db, "next"), stage(db, "inbox")) == (["c", "a"], ["b"])
    assert client.post(f"{board}/cards/1/move", data={"stage": "doing"}).status_code == 422


def test_card_up_swaps_with_previous(client, db, board):
    client.post(f"{board}/cards", data={"text": "a\nb\nc"})
    client.post(f"{board}/cards/3/up")
    assert stage(db, "inbox") == ["a", "c", "b"]
    client.post(f"{board}/cards/1/up")  # already first: nothing changes
    assert stage(db, "inbox") == ["a", "c", "b"]


def test_edit_and_delete_card(client, db, board):
    client.post(f"{board}/cards", data={"text": "a\nb"})
    assert client.post(f"{board}/cards/1", data={"body": " <b>novo</b> "}).status_code == 303
    assert "<b>novo</b>" not in client.get(board).text  # escaped
    rejected = client.post(f"{board}/cards/1", data={"body": "y" * 501})
    assert rejected.status_code == 422 and "y" * 501 in rejected.text
    assert stage(db, "inbox") == ["<b>novo</b>", "b"]
    assert client.post(f"{board}/cards/1/delete").status_code == 303
    assert stage(db, "inbox") == ["b"]


ACTIONS = [("", {"body": "x"}), ("/move", {"stage": "next"}), ("/up", {}), ("/delete", {})]


@pytest.mark.parametrize(("action", "data"), ACTIONS)
def test_card_of_another_project_is_404(client, db, board, action, data):
    other = client.post("/projects", data={"name": "Figurinha"}).headers["location"]
    client.post(f"{board}/cards", data={"text": "a"})
    assert client.post(f"{other}/cards/1{action}", data=data).status_code == 404
    assert client.post(f"{board}/cards/99{action}", data=data).status_code == 404
    assert stage(db, "inbox") == ["a"]


def test_cards_require_session(client, db, board):
    client.post(f"{board}/cards", data={"text": "a"})
    anonymous = TestClient(client.app, base_url="https://testserver", follow_redirects=False)
    for path in ("/cards", *(f"/cards/1{action}" for action, _ in ACTIONS)):
        response = anonymous.post(board + path, data={"text": "b", "body": "b", "stage": "done"})
        assert response.headers["location"].startswith("/login")
    assert stage(db, "inbox") == ["a"]


def test_update_card_to_a_position(db, client, board):
    cards.add_cards(db, 1, cards.parse_lines("a\nb\nc"), NOW)
    cards.update_card(db, 3, NOW, position=1)
    assert stage(db, "inbox") == ["c", "a", "b"]
    cards.update_card(db, 3, NOW, stage="next", position=9)  # past the end: last
    cards.update_card(db, 1, NOW, stage="next", position=1)
    assert stage(db, "next") == ["a", "c"]
    with pytest.raises(ValueError, match="position"):
        cards.update_card(db, 1, NOW, position=0)


def test_parallel_moves_keep_text_and_order(client, db, board):
    """Requests run in worker threads: two at once (MCP and a click) must not mix their reads and writes."""
    with ThreadPoolExecutor(4) as pool:
        for _ in range(40):
            project = pr.create_project(db, "x", "", NOW)
            cards.add_cards(db, project, ["first", "second"], NOW, "next")
            ids = [c.id for c in cards.add_cards(db, project, ["a", "b", "c", "d"], NOW)]
            url = f"/projects/{project}/cards"
            codes = pool.map(lambda i, url=url: client.post(f"{url}/{i}/move", data={"stage": "next"}), ids)
            assert [r.status_code for r in codes] == [303] * 4
            moved = stage(db, "next", project)
            assert moved[:2] == ["first", "second"] and sorted(moved[2:]) == ["a", "b", "c", "d"]


def test_evaluating_an_active_project_shows_the_result(client, db, board):
    client.app.state.analyst = None
    response = client.post(f"{board}/evaluate", data={"idea_md": "Arena de modelos"})
    assert '<details class="study-form" open>' in client.get(response.headers["location"]).text
    assert '<details class="study-form" open>' not in client.get(board).text
