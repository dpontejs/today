import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from conftest import PASSPHRASE
from fastapi.testclient import TestClient

from today import db as database
from today.app import create_app
from today.config import Settings
from today.jobs.repo import to_db
from today.projects import cards
from today.projects import repo as pr
from today.projects.evaluate import IdeaEvaluation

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


def titles(db: sqlite3.Connection, stage: str, project_id: int = 1) -> list[str]:
    return [c.title for c in cards.list_cards(db, project_id) if c.stage == stage]


def seed(db: sqlite3.Connection, *names: str, project: int = 1, stage: str = "backlog", tags=()) -> list[int]:
    new = [cards.NewCard(n, tags=tags) for n in names]
    return [c.id for c in cards.add_cards(db, project, new, NOW, stage)]


# --- tabs ------------------------------------------------------------------------------------------


def tabs(html: str) -> list[str]:
    nav = re.search(r'<nav class="project-tabs".*?</nav>', html, re.S).group(0)
    return re.findall(r">([^<>]+)</a>", nav)


def test_projects_opens_the_first_board_or_the_new_project_form(client):
    assert client.get("/projects").headers["location"] == "/projects/new"
    for name in ("Pathotech", "Geral"):
        client.post("/projects", data={"name": name})
    assert client.get("/projects").headers["location"] == "/projects/1"


def test_one_tab_per_open_project_and_plus_at_the_end(client, board):
    client.post("/projects", data={"name": "Geral"})
    assert tabs(client.get(board).text) == ["Pathotech", "Geral", "+"]
    client.post("/projects/2/status", data={"status": "done"})
    assert tabs(client.get(board).text) == ["Pathotech", "+"]
    assert tabs(client.get("/projects/2").text) == ["Pathotech", "Geral", "+"]  # open it and it has its tab
    assert 'href="/projects/2"' in client.get("/projects/new").text  # closed projects are listed there


def test_project_with_only_a_name_is_active_and_not_evaluated(client, db, board):
    assert board == "/projects/1"
    project = pr.get_project(db, 1)
    assert (project.name, project.status, project.evaluation) == ("Pathotech", "active", None)
    html = client.get(board).text
    assert html.index("BACKLOG") < html.index("EM IMPLEMENTAÇÃO") < html.index("FEITOS")
    assert "Avaliação pendente" not in client.get(f"{board}/about").text  # nothing was asked to the analyst


def test_delete_project_takes_its_cards_and_only_them(client, db, board):
    client.post("/projects", data={"name": "Geral"})
    seed(db, "a", "b", tags=["bug"])
    (kept,) = seed(db, "c", project=2, tags=["bug"])
    assert "Apagar &#34;Pathotech&#34; e os 2 cards dele?" in client.get(f"{board}/about").text

    response = client.post(f"{board}/delete")

    assert response.status_code == 303 and response.headers["location"] == "/projects"
    assert client.post(f"{board}/delete").status_code == 404
    assert [p.name for p in pr.list_projects(db)] == ["Geral"]
    assert [r["card_id"] for r in db.execute("SELECT card_id FROM card_tags")] == [kept]


def test_ids_of_deleted_projects_and_cards_are_never_reused(client, db, board):
    """A page left open on the phone must not act on whatever was created after the deletion."""
    (card,) = seed(db, "a")
    client.post(f"{board}/delete")
    new = client.post("/projects", data={"name": "New"}).headers["location"]
    assert new != board
    assert seed(db, "b", project=int(new.rpartition("/")[2])) != [card]
    assert client.post(f"{board}/delete").status_code == 404


def test_page_of_a_deleted_project_goes_to_the_others(client, board):
    """Back or reload after deleting: the installed app has no address bar to leave an error page."""
    client.post(f"{board}/delete")
    for page in (board, f"{board}/about"):
        assert client.get(page).headers["location"] == "/projects"


def test_project_deleted_during_its_evaluation(client, db, board):
    class Deletes:
        def complete(self, **_):
            pr.delete_project(db, 1)
            return IdeaEvaluation(
                verdict="v",
                score=1,
                covers=[],
                already_shown=[],
                missing=[],
                scope_suggestions=[],
                effort_note="",
            )

    client.app.state.analyst = Deletes()
    assert client.post(f"{board}/evaluate", data={"idea_md": "x"}).status_code == 303
    assert pr.list_projects(db) == []


def test_card_added_under_a_filter_of_past_days_is_shown(client, db, board):
    client.post("/projects/1/cards", data={"text": "old", "tags": "bug"})
    r = client.post(f"{board}/cards?tag=bug&from=2026-12-01", data={"text": "new", "tags": "bug"})
    assert r.headers["location"] == f"{board}?tag=bug"


def test_delete_project_requires_session(client, db, board):
    anonymous = TestClient(client.app, base_url="https://testserver", follow_redirects=False)
    assert anonymous.post(f"{board}/delete").headers["location"].startswith("/login")
    assert pr.get_project(db, 1) is not None


def test_evaluating_without_an_idea_is_422(client, board):
    assert client.post(f"{board}/evaluate", data={"idea_md": " "}).status_code == 422


# --- cards -----------------------------------------------------------------------------------------


def test_pasted_list_becomes_one_card_per_line(client, db, board):
    seed(db, "older")
    lines = [
        "- Arena dos 3 provedores",
        "",
        "* Chave de API",
        "• Histórico",
        "  sem marcador ",
        "-",
        "-5% de custo",
    ]
    data = {"text": "\r\n".join(lines), "tags": "Cliente, #API"}
    response = client.post(f"{board}/cards", data=data)
    assert response.status_code == 303 and response.headers["location"] == board
    assert titles(db, "backlog") == [
        "Arena dos 3 provedores",
        "Chave de API",
        "Histórico",
        "sem marcador",
        "-5% de custo",
        "older",
    ]
    assert cards.list_cards(db, 1)[0].tags == ("api", "cliente")


@pytest.mark.parametrize(
    "data",
    [
        {"text": "  \n "},
        {"text": "ok\n" + "x" * 501},
        {"text": "a\n" * 101},
        {"text": "ok", "tags": "t" * 31},
        {"text": "ok", "tags": ",".join(f"t{i}" for i in range(11))},
    ],
)
def test_bad_line_keeps_draft_and_creates_nothing(client, db, board, data):
    response = client.post(f"{board}/cards", data={**data, "stage": "doing"})
    assert response.status_code == 422
    assert data["text"].strip() in response.text and data.get("tags", "") in response.text
    assert cards.list_cards(db, 1) == []


def test_card_is_created_in_the_column_of_the_button(client, db, board):
    client.post(f"{board}/cards", data={"text": "a", "stage": "doing"})
    assert titles(db, "doing") == ["a"]
    assert client.post(f"{board}/cards", data={"text": "a", "stage": "next"}).status_code == 422


def test_dragged_card_goes_below_the_one_above_it(client, db, board):
    a, b, c = seed(db, "a", "b", "c")
    x, _ = seed(db, "x", "y", stage="doing")
    for card, after in ((c, x), (a, 0)):
        r = client.post(f"{board}/cards/{card}/move", data={"stage": "doing", "after": after})
        assert r.status_code == 303
    assert (titles(db, "doing"), titles(db, "backlog")) == (["a", "x", "c", "y"], ["b"])
    client.post(f"{board}/cards/{a}/move", data={"stage": "doing", "after": c})  # inside the column
    assert titles(db, "doing") == ["x", "c", "a", "y"]
    client.post(f"{board}/cards/{a}/move", data={"stage": "doing", "after": b})  # b is elsewhere: top
    assert titles(db, "doing") == ["a", "x", "c", "y"]
    assert client.post(f"{board}/cards/{a}/move", data={"stage": "next"}).status_code == 422


def test_edit_card_and_move_it_with_the_column_buttons(client, db, board):
    a, _ = seed(db, "a", "b")
    seed(db, "x", stage="doing")
    url = f"{board}/cards/{a}"
    assert f'action="{url}"' in client.get(url).text
    data = {"title": " <b>novo</b> ", "description": "linha 1\r\nlinha 2", "tags": "Bug, bug, api"}
    assert client.post(url, data=data).status_code == 303
    card = cards.get_card(db, a)
    assert (card.title, card.description, card.tags) == ("<b>novo</b>", "linha 1\nlinha 2", ("api", "bug"))
    assert card.stage == "backlog" and titles(db, "backlog") == [
        "<b>novo</b>",
        "b",
    ]  # saving does not move it
    assert "<b>novo</b>" not in client.get(url).text  # escaped

    client.post(url, data={"title": "a", "stage": "doing"})
    assert titles(db, "doing") == ["a", "x"]
    assert cards.get_card(db, a).tags == ()  # the form always sends every field


def test_saving_an_open_card_keeps_what_claude_changed_meanwhile(client, db, board):
    (a,) = seed(db, "a", tags=["old"])
    cards.update_card(db, a, NOW, description="line 1\nline 2")
    opened = {"was_title": "a", "was_description": "line 1\r\nline 2", "was_tags": "old"}
    form = {"title": "a", "description": "line 1\r\nline 2", "tags": "old", **opened}
    cards.update_card(db, a, NOW, description="PR link", tags=["new"])

    client.post(f"{board}/cards/{a}", data={**form, "stage": "doing"})  # only the column was touched
    card = cards.get_card(db, a)
    assert (card.stage, card.description, card.tags) == ("doing", "PR link", ("new",))

    client.post(f"{board}/cards/{a}", data={**form, "title": "b", "tags": ""})  # title and tags were
    card = cards.get_card(db, a)
    assert (card.title, card.description, card.tags) == ("b", "PR link", ())


def test_rejected_edit_keeps_the_draft(client, db, board):
    (a,) = seed(db, "a")
    draft = {"title": "y" * 501, "description": "kept text", "tags": "kept-tag"}
    response = client.post(f"{board}/cards/{a}", data=draft)
    assert response.status_code == 422
    assert all(value in response.text for value in draft.values())
    assert cards.get_card(db, a).title == "a"


def test_delete_card_takes_its_tags(client, db, board):
    a, _ = seed(db, "a", "b", tags=["bug"])
    assert client.post(f"{board}/cards/{a}/delete").status_code == 303
    assert titles(db, "backlog") == ["b"]
    assert db.execute("SELECT COUNT(*) FROM card_tags").fetchone()[0] == 1


def test_filter_by_tag_survives_every_action(client, db, board):
    seed(db, "com api", tags=["rate limit"])
    (other,) = seed(db, "sem tag")
    filtered = f"{board}?tag=rate+limit"
    html = client.get(filtered).text
    assert "com api" in html and "sem tag" not in html
    assert 'value="rate limit"' in html  # a new card starts with the tag, so that it shows up
    for action, data in (("", {"title": "x"}), ("/move", {"stage": "done"}), ("/delete", {})):
        r = client.post(f"{board}/cards/{other}{action}?tag=rate+limit", data=data)
        assert r.headers["location"] == filtered
    assert "com api" in client.get(f"{board}?tag=gone").text  # unknown tag: the whole board


def test_stage_date_changes_only_with_the_column(db, board):
    (a,) = seed(db, "a")
    later = NOW + timedelta(days=2)
    cards.update_card(db, a, later, title="b", position=1, stage="backlog")
    assert cards.get_card(db, a).stage_at == to_db(NOW)
    cards.update_card(db, a, later, stage="doing")
    assert cards.get_card(db, a).stage_at == to_db(later)


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("from=2026-12-09", ["night of 9", "day 9"]),  # one day, in the owner's time zone
        ("from=2026-12-08&to=2026-12-09", ["night of 9", "day 9", "day 8"]),
        ("from=2026-12-09&to=2026-12-08", ["night of 9", "day 9", "day 8"]),  # swapped
        ("to=2026-12-08", ["day 8"]),
        ("from=2026-12-09&to=2026-12-10&tag=bug", ["day 10"]),
        ("from=x&to=", ["day 10", "night of 9", "day 9", "day 8"]),  # not a date: no filter
    ],
)
def test_filter_by_day_or_interval_and_tag(client, db, board, query, expected):
    when = {"day 8": NOW - timedelta(days=1), "day 9": NOW, "day 10": NOW + timedelta(days=1)}
    when["night of 9"] = datetime(2026, 12, 10, 1, 0, tzinfo=UTC)  # 22:00 of the 9th in Fortaleza
    for name in ("day 8", "day 9", "night of 9", "day 10"):
        tags = ["bug"] if name in ("day 8", "day 10") else []
        cards.add_cards(db, 1, [cards.NewCard(name, tags=tags)], when[name], "done")
    html = client.get(f"{board}?{query}").text
    assert re.findall(r'draggable="false"[^>]*>([^<]+)</a>', html) == expected


def test_date_filter_survives_every_action(client, db, board):
    a, _ = seed(db, "a", "b", tags=["bug"])
    query = "tag=bug&from=2026-12-01&to=2026-12-09"
    html = client.get(f"{board}?{query}").text
    escaped = query.replace("&", "&amp;")
    assert f'action="{board}/cards?{escaped}"' in html
    assert f'data-move="{board}/cards/{a}/move?{escaped}"' in html
    assert f'href="{board}?from=2026-12-01&amp;to=2026-12-09"' in html  # all tags, same dates
    assert f'href="{board}?tag=bug"' in html  # clear the dates, same tag
    for path, data in (("", {"text": "c"}), (f"/{a}/move", {"stage": "done"}), (f"/{a}/delete", {})):
        r = client.post(f"{board}/cards{path}?{query}", data=data)
        assert r.headers["location"] == f"{board}?{query}"


def test_tags_of_other_projects_do_not_show(client, db, board):
    client.post("/projects", data={"name": "Geral"})
    seed(db, "a", project=2, tags=["prancheta"])
    assert cards.list_tags(db, 1) == [] and cards.list_tags(db, 2) == ["prancheta"]


ACTIONS = [("", {"title": "x"}), ("/move", {"stage": "doing"}), ("/delete", {})]


@pytest.mark.parametrize(("action", "data"), ACTIONS)
def test_card_of_another_project_is_404(client, db, board, action, data):
    other = client.post("/projects", data={"name": "Figurinha"}).headers["location"]
    seed(db, "a")
    assert client.post(f"{other}/cards/1{action}", data=data).status_code == 404
    assert client.post(f"{board}/cards/99{action}", data=data).status_code == 404
    assert client.get(f"{other}/cards/1").status_code == 404
    assert titles(db, "backlog") == ["a"]


def test_cards_require_session(client, db, board):
    seed(db, "a")
    anonymous = TestClient(client.app, base_url="https://testserver", follow_redirects=False)
    for path in ("/cards", *(f"/cards/1{action}" for action, _ in ACTIONS)):
        response = anonymous.post(board + path, data={"text": "b", "title": "b", "stage": "done"})
        assert response.headers["location"].startswith("/login")
    assert titles(db, "backlog") == ["a"]


def test_update_card_to_a_position(db, board):
    a, b, c = seed(db, "a", "b", "c")
    cards.update_card(db, c, NOW, position=1)
    assert titles(db, "backlog") == ["c", "a", "b"]
    cards.update_card(db, c, NOW, stage="doing", position=9)  # past the end: last
    cards.update_card(db, a, NOW, stage="doing")  # no position: top
    assert titles(db, "doing") == ["a", "c"]
    with pytest.raises(ValueError, match="position"):
        cards.update_card(db, b, NOW, position=0)


def test_parallel_moves_keep_text_and_order(client, db, board):
    """Requests run in worker threads: two at once (MCP and a click) must not mix their reads and writes."""
    with ThreadPoolExecutor(4) as pool:
        for _ in range(40):
            project = pr.create_project(db, "x", "", NOW)
            seed(db, "first", "second", project=project, stage="doing")
            ids = seed(db, "a", "b", "c", "d", project=project)
            url = f"/projects/{project}/cards"
            codes = pool.map(lambda i, url=url: client.post(f"{url}/{i}/move", data={"stage": "doing"}), ids)
            assert [r.status_code for r in codes] == [303] * 4
            moved = titles(db, "doing", project)
            assert moved[4:] == ["first", "second"] and sorted(moved[:4]) == ["a", "b", "c", "d"]


def test_rebuilding_the_tables_keeps_projects_cards_and_tags(tmp_path, monkeypatch):
    """`projects` is dropped with foreign keys on, which deletes the rows that reference it."""
    old = tmp_path / "migrations"
    old.mkdir()
    for file in database.MIGRATIONS_DIR.glob("*.sql"):
        if file.name < "014":
            (old / file.name).write_text(file.read_text())
    conn = database.connect(tmp_path / "t.db")
    with monkeypatch.context() as m:
        m.setattr(database, "MIGRATIONS_DIR", old)
        database.migrate(conn)
    for name in ("Pathotech", "Geral"):
        pr.create_project(conn, name, "idea; with semicolon", NOW)
    pr.update_project(conn, 2, NOW, status="done", repo_url="https://x", evaluation={"score": 1})
    seed(conn, "a", "b", project=1, tags=["bug", "api"])
    seed(conn, "c", project=2, stage="done", tags=["bug"])

    def everything():
        return pr.list_projects(conn), cards.list_cards(conn, 1), cards.list_cards(conn, 2)

    before = everything()
    assert database.migrate(conn)[0] == "014_ids_never_reused.sql"
    assert everything() == before
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    pr.delete_project(conn, 2)  # the cascade still works, and only there
    assert cards.list_cards(conn, 2) == [] and cards.list_cards(conn, 1) == before[1]
    assert conn.execute("SELECT COUNT(*) FROM card_tags").fetchone()[0] == 4
    assert pr.create_project(conn, "New", "", NOW) == 3
    conn.close()


def test_migration_turns_copied_notes_into_done_cards_with_tags(tmp_path, monkeypatch):
    old = tmp_path / "migrations"
    old.mkdir()
    for file in database.MIGRATIONS_DIR.glob("*.sql"):
        if file.name < "012":
            (old / file.name).write_text(file.read_text())
    conn = database.connect(tmp_path / "t.db")
    with monkeypatch.context() as m:
        m.setattr(database, "MIGRATIONS_DIR", old)
        database.migrate(conn)
    pr.create_project(conn, "Pathotech", "", NOW)
    rows = [
        (1, "Medidor: Justificar", "inbox"),
        (2, "Prancheta: Mais cores", "next"),
        (84, "Outro", "inbox"),
        (85, "Anotado", "inbox"),
        (86, "Próximo", "next"),
        (87, "Pronto", "done"),
    ]
    for i, (card_id, body, stage) in enumerate(rows):
        conn.execute(
            "INSERT INTO project_cards VALUES (?, 1, ?, ?, ?, '2026-12-09', '2026-12-09')",
            (card_id, body, stage, i),
        )

    database.migrate(conn)

    assert [(c.id, c.title, c.stage, c.tags) for c in cards.list_cards(conn, 1)] == [
        (86, "Próximo", "backlog", ()),  # what was next stays above what was only noted
        (85, "Anotado", "backlog", ()),
        (2, "Mais cores", "done", ("prancheta",)),
        (1, "Justificar", "done", ("medidor",)),
        (84, "Outro", "done", ()),
        (87, "Pronto", "done", ()),
    ]
    conn.close()
