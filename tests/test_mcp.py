import sqlite3
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from conftest import PASSPHRASE
from fastapi.testclient import TestClient

from today import mcp_server
from today.app import create_app
from today.config import Settings
from today.items.reminders import add_reminders
from today.items.repo import ItemIn, create_item, get_item
from today.jobs.models import JobPosting
from today.jobs.repo import upsert_jobs

TZ = ZoneInfo("America/Fortaleza")
NOW = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)  # 09:00 in Fortaleza
TOKEN = "t" * 40
MCP_HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


def draft(title: str, due_at: str, **extra) -> mcp_server.DraftIn:
    return mcp_server.DraftIn(title=title, due_at=due_at, **extra)


# --- tool functions, called directly ---------------------------------------------------------------


def test_create_items_naive_due_is_local(conn: sqlite3.Connection):
    result = mcp_server.create_items(conn, [draft("Review ch. 3", "2026-11-11T09:00")], NOW, TZ)

    assert result["skipped_source_keys"] == []
    (created,) = result["created"]
    assert created["due_at"] == "2026-11-11T09:00:00-03:00"
    assert created["source"] == "mcp"
    row = conn.execute("SELECT due_at FROM items WHERE id = ?", (created["id"],)).fetchone()
    assert row["due_at"] == "2026-11-11T12:00:00+00:00"


def test_create_items_keeps_explicit_offset(conn: sqlite3.Connection):
    result = mcp_server.create_items(conn, [draft("x", "2026-11-11T12:00:00+00:00")], NOW, TZ)
    assert result["created"][0]["due_at"] == "2026-11-11T09:00:00-03:00"


def test_create_items_is_idempotent_by_source_key(conn: sqlite3.Connection):
    batch = [
        draft("Book ch. 1-2", "2026-11-30T18:00", source_key="roadmap:M0:book-ch-1-2"),
        draft("PySpark track", "2026-11-30T18:00", source_key="roadmap:M0:pyspark"),
    ]
    first = mcp_server.create_items(conn, batch, NOW, TZ)
    second = mcp_server.create_items(conn, batch, NOW, TZ)

    assert len(first["created"]) == 2
    assert second["created"] == []
    assert second["skipped_source_keys"] == ["roadmap:M0:book-ch-1-2", "roadmap:M0:pyspark"]
    assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 2


def test_create_items_rejects_more_than_100(conn: sqlite3.Connection):
    batch = [draft(f"t{i}", "2026-11-11T09:00") for i in range(101)]
    with pytest.raises(ValueError, match="at most 100"):
        mcp_server.create_items(conn, batch, NOW, TZ)
    assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0


def test_list_items_buckets_in_local_time(conn: sqlite3.Connection):
    create_item(conn, ItemIn(title="late", due_at=NOW - timedelta(days=1)), NOW)
    create_item(conn, ItemIn(title="soon", due_at=NOW + timedelta(hours=1)), NOW)
    create_item(conn, ItemIn(title="thursday", due_at=NOW + timedelta(days=2)), NOW)
    create_item(conn, ItemIn(title="in ten days", due_at=NOW + timedelta(days=10)), NOW)

    result = mcp_server.list_items(conn, NOW, TZ, days=7)

    assert [i["title"] for i in result["late"]] == ["late"]
    assert [i["title"] for i in result["today"]] == ["soon"]
    assert [i["title"] for i in result["next"]] == ["thursday"]
    assert result["today"][0]["due_at"] == "2026-11-10T10:00:00-03:00"
    assert [i["title"] for i in mcp_server.list_items(conn, NOW, TZ, days=14)["next"]] == [
        "thursday",
        "in ten days",
    ]


def test_list_items_rejects_silly_window(conn: sqlite3.Connection):
    with pytest.raises(ValueError, match="between 1 and 60"):
        mcp_server.list_items(conn, NOW, TZ, days=0)


def test_complete_and_reopen_item(conn: sqlite3.Connection):
    item = create_item(conn, ItemIn(title="a", due_at=NOW + timedelta(hours=1)), NOW)

    assert mcp_server.complete_item(conn, item.id, NOW, TZ)["status"] == "done"
    assert mcp_server.reopen_item(conn, item.id, TZ)["status"] == "open"
    with pytest.raises(ValueError, match="item 999 not found"):
        mcp_server.complete_item(conn, 999, NOW, TZ)
    with pytest.raises(ValueError, match="item 999 not found"):
        mcp_server.reopen_item(conn, 999, TZ)


# --- over HTTP ------------------------------------------------------------------------------------


@pytest.fixture
def mcp_settings(settings: Settings) -> Settings:
    return Settings(**{**settings.__dict__, "api_token": TOKEN})


@pytest.fixture
def client(mcp_settings: Settings):
    app = create_app(mcp_settings)
    app.state.clock = lambda: NOW
    with TestClient(app, base_url="https://testserver", follow_redirects=False) as c:
        yield c


def rpc(client: TestClient, method: str, params: dict | None = None, headers: dict | None = None):
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers=headers or MCP_HEADERS)


def test_mcp_requires_token(client: TestClient):
    no_auth = {k: v for k, v in MCP_HEADERS.items() if k != "Authorization"}
    assert rpc(client, "tools/list", headers=no_auth).status_code == 401
    wrong = {**MCP_HEADERS, "Authorization": "Bearer nope"}
    assert rpc(client, "tools/list", headers=wrong).status_code == 401


def test_mcp_absent_without_api_token(settings: Settings):
    with TestClient(create_app(settings), base_url="https://testserver") as c:
        assert rpc(c, "tools/list").status_code == 404


def test_mcp_lists_tools(client: TestClient):
    response = rpc(client, "tools/list")

    assert response.status_code == 200
    names = {tool["name"] for tool in response.json()["result"]["tools"]}
    assert names == {
        "get_roadmap",
        "save_stage",
        "complete_step",
        "reopen_step",
        "export_notes",
        "list_items",
        "create_items",
        "complete_item",
        "reopen_item",
        "update_item",
        "delete_item",
        "list_jobs",
        "update_job_status",
        "get_profile",
        "set_profile",
        "get_gap_stats",
        "list_projects",
        "get_project",
        "update_project",
        "list_voice_samples",
        "add_voice_sample",
        "upsert_track",
        "list_tracks",
        "get_track",
        "add_attempt",
        "list_attempts",
        "add_error",
        "update_error",
        "list_errors",
        "set_error_reviewed",
        "create_project",
        "delete_project",
        "add_cards",
        "update_card",
        "update_cards",
        "delete_card",
        "list_notes",
        "create_note",
        "update_note",
        "delete_note",
    }


def test_mcp_over_http_end_to_end(client: TestClient):
    args = {"items": [{"title": "Introduction to Docker", "due_at": "2026-11-10T15:00"}]}
    response = rpc(client, "tools/call", {"name": "create_items", "arguments": args})

    assert response.status_code == 200
    result = response.json()["result"]
    assert not result.get("isError")
    created = result["structuredContent"]["created"][0]
    assert get_item(client.app.state.conn, created["id"]).title == "Introduction to Docker"

    client.post("/login", data={"passphrase": PASSPHRASE})
    assert "Introduction to Docker" in client.get("/").text


def test_mcp_tool_error_is_reported(client: TestClient):
    response = rpc(client, "tools/call", {"name": "complete_item", "arguments": {"id": 999}})

    result = response.json()["result"]
    assert result["isError"] is True
    assert "item 999 not found" in result["content"][0]["text"]


# --- edit, delete and reminders -------------------------------------------------------------------


def test_update_item_changes_only_given_fields(conn: sqlite3.Connection):
    item = create_item(conn, ItemIn(title="old", due_at=NOW + timedelta(days=2), notes="keep"), NOW)

    out = mcp_server.update_item(conn, item.id, NOW, TZ, title="new", due_at="2026-11-20T09:00")

    assert (out["title"], out["due_at"], out["notes"]) == ("new", "2026-11-20T09:00:00-03:00", "keep")
    row = conn.execute("SELECT title, due_at, notes FROM items WHERE id = ?", (item.id,)).fetchone()
    assert tuple(row) == ("new", "2026-11-20T12:00:00+00:00", "keep")


def test_update_item_can_clear_notes(conn: sqlite3.Connection):
    item = create_item(conn, ItemIn(title="a", due_at=NOW + timedelta(days=2), notes="x"), NOW)
    assert mcp_server.update_item(conn, item.id, NOW, TZ, notes="")["notes"] is None


def test_update_item_validates(conn: sqlite3.Connection):
    item = create_item(conn, ItemIn(title="a", due_at=NOW + timedelta(days=2)), NOW)
    with pytest.raises(ValueError, match="nothing to update"):
        mcp_server.update_item(conn, item.id, NOW, TZ)
    with pytest.raises(ValueError, match="title"):
        mcp_server.update_item(conn, item.id, NOW, TZ, title="  ")
    with pytest.raises(ValueError, match="due_at"):
        mcp_server.update_item(conn, item.id, NOW, TZ, due_at="friday")
    with pytest.raises(ValueError, match="item 999 not found"):
        mcp_server.update_item(conn, 999, NOW, TZ, title="x")


def test_update_item_replaces_unsent_reminders_only(conn: sqlite3.Connection):
    item = create_item(conn, ItemIn(title="exam", due_at=datetime(2026, 11, 20, 12, 0, tzinfo=UTC)), NOW)
    add_reminders(
        conn, item.id, [datetime(2026, 11, 13, 12, 0, tzinfo=UTC), datetime(2026, 11, 19, 22, 0, tzinfo=UTC)]
    )
    conn.execute("UPDATE reminders SET sent_at = ? WHERE remind_at LIKE '2026-11-13%'", (NOW.isoformat(),))

    out = mcp_server.update_item(conn, item.id, NOW, TZ, reminders=["2026-11-20T08:00", "2026-11-01T09:00"])

    # the sent one stays (history), the unsent one is replaced, the past one is dropped
    assert out["reminders"] == ["2026-11-13T09:00:00-03:00", "2026-11-20T08:00:00-03:00"]


def test_delete_item_removes_item_and_reminders(conn: sqlite3.Connection):
    item = create_item(conn, ItemIn(title="a", due_at=NOW + timedelta(days=2)), NOW)
    add_reminders(conn, item.id, [NOW + timedelta(days=1)])

    assert mcp_server.delete_item(conn, item.id) == {"deleted": item.id}
    assert get_item(conn, item.id) is None
    assert conn.execute("SELECT COUNT(*) FROM reminders").fetchone()[0] == 0
    with pytest.raises(ValueError, match="item 999 not found"):
        mcp_server.delete_item(conn, 999)


def test_create_items_with_reminders(conn: sqlite3.Connection):
    batch = [draft("exam", "2026-11-20T09:00", reminders=["2026-11-19T19:00", "2026-11-25T09:00"])]

    (created,) = mcp_server.create_items(conn, batch, NOW, TZ)["created"]

    assert created["reminders"] == ["2026-11-19T19:00:00-03:00"]  # after the event: dropped


def test_list_items_shows_reminders(conn: sqlite3.Connection):
    item = create_item(conn, ItemIn(title="a", due_at=NOW + timedelta(hours=5)), NOW)
    add_reminders(conn, item.id, [NOW + timedelta(hours=4)])

    (listed,) = mcp_server.list_items(conn, NOW, TZ)["today"]

    assert listed["reminders"] == ["2026-11-10T13:00:00-03:00"]


def test_mcp_lists_edit_and_delete_tools(client: TestClient):
    names = {tool["name"] for tool in rpc(client, "tools/list").json()["result"]["tools"]}
    assert {"update_item", "delete_item"} <= names


# --- jobs (feature 07) ----------------------------------------------------------------------------


def seed_jobs(conn: sqlite3.Connection) -> list[int]:
    jobs = [
        JobPosting(
            source="gupy",
            external_id=str(n),
            company="Acme",
            title=f"ML Engineer {n}",
            location=None,
            workplace="remote",
            description="x" * 5000 if n == 1 else "short",
            url=f"https://acme.gupy.io/job/{n}",
            published_at=NOW,
        )
        for n in (1, 2)
    ]
    upsert_jobs(conn, jobs, NOW)
    return [r["id"] for r in conn.execute("SELECT id FROM jobs ORDER BY external_id")]


def test_mcp_list_jobs_filters_by_status(conn: sqlite3.Connection):
    first, second = seed_jobs(conn)
    mcp_server.update_job_status(conn, second, "interested", NOW, TZ)

    new = mcp_server.list_jobs(conn, TZ, status="new", limit=30)
    interested = mcp_server.list_jobs(conn, TZ, status="interested", limit=30)
    every = mcp_server.list_jobs(conn, TZ, status="all", limit=30)

    assert [j["id"] for j in new] == [first]
    assert [j["id"] for j in interested] == [second]
    assert len(every) == 2
    assert new[0]["first_seen_at"] == "2026-11-10T09:00:00-03:00"
    assert len(new[0]["description"]) <= mcp_server.MAX_DESCRIPTION + 1


def test_mcp_update_job_status_rejects_unknown_status(conn: sqlite3.Connection):
    (job_id, _) = seed_jobs(conn)

    with pytest.raises(ValueError, match="status must be one of"):
        mcp_server.update_job_status(conn, job_id, "hired", NOW, TZ)
    with pytest.raises(ValueError, match="limit"):
        mcp_server.list_jobs(conn, TZ, status="new", limit=0)
    assert mcp_server.update_job_status(conn, job_id, "applied", NOW, TZ)["status"] == "applied"


def test_mcp_jobs_require_bearer_token(client: TestClient):
    seed_jobs(client.app.state.conn)
    call = {"name": "list_jobs", "arguments": {}}
    no_auth = {k: v for k, v in MCP_HEADERS.items() if k != "Authorization"}

    assert rpc(client, "tools/call", call, headers=no_auth).status_code == 401
    response = rpc(client, "tools/call", call)
    result = response.json()["result"]
    assert not result.get("isError")
    assert [j["title"] for j in result["structuredContent"]["result"]] == ["ML Engineer 2", "ML Engineer 1"]

    bad = rpc(client, "tools/call", {"name": "update_job_status", "arguments": {"id": 1, "status": "hired"}})
    assert bad.json()["result"]["isError"] is True


# --- profile and analyses (feature 08) ------------------------------------------------------------


def scored(score: int):
    from today.jobs.models import JobAnalysis

    return JobAnalysis(
        meets=["Python"], gaps=[], workplace="remote", location=None, company_summary="x",
        seniority="junior", target_company=False, score=score, verdict="ok",
    )  # fmt: skip


def test_mcp_set_and_get_profile(client: TestClient):
    def call(name: str, arguments: dict) -> dict:
        result = rpc(client, "tools/call", {"name": name, "arguments": arguments}).json()["result"]
        assert not result.get("isError"), result
        return result["structuredContent"]

    assert call("get_profile", {}) == {"body_md": "", "updated": False}
    assert call("set_profile", {"body_md": "# Perfil\nPython"})["updated"] is True
    assert call("get_profile", {})["body_md"] == "# Perfil\nPython"
    bad = rpc(client, "tools/call", {"name": "set_profile", "arguments": {"body_md": "  "}})
    assert bad.json()["result"]["isError"] is True


def test_mcp_list_jobs_min_score(conn: sqlite3.Connection):
    from today.jobs.analysis_repo import store_analysis

    first, second = seed_jobs(conn)
    store_analysis(conn, first, scored(65), "sonnet", NOW)
    store_analysis(conn, second, scored(90), "sonnet", NOW)
    unscored = JobPosting(
        source="gupy", external_id="3", company="Acme", title="ML 3", location=None,
        workplace=None, description=None, url="https://x", published_at=None,
    )  # fmt: skip
    upsert_jobs(conn, [unscored], NOW)

    strong = mcp_server.list_jobs(conn, TZ, min_score=70)
    assert [(j["id"], j["score"]) for j in strong] == [(second, 90)]
    assert strong[0]["analysis"]["verdict"] == "ok" and strong[0]["status"] == "analyzed"

    both = mcp_server.list_jobs(conn, TZ, min_score=60)
    assert [j["score"] for j in both] == [90, 65]

    every = mcp_server.list_jobs(conn, TZ, status="all")
    assert {j["title"]: j["score"] for j in every}["ML 3"] is None
    assert mcp_server.list_jobs(conn, TZ, min_score=60, status="interested") == []


def test_mcp_projects_gap_stats_and_voice_samples(client: TestClient):
    """The tools the /fechar-projeto skill uses, through the real MCP endpoint."""
    from today.projects import repo as projects_repo

    def call(name: str, arguments: dict):
        result = rpc(client, "tools/call", {"name": name, "arguments": arguments}).json()["result"]
        assert not result.get("isError"), result
        return result["structuredContent"]

    def error(name: str, arguments: dict) -> bool:
        return (
            rpc(client, "tools/call", {"name": name, "arguments": arguments}).json()["result"].get("isError")
        )

    conn = client.app.state.conn
    pid = projects_repo.create_project(conn, "credit-risk", "Risco de crédito", NOW)

    assert call("get_gap_stats", {"days": 60}) == {"result": []}
    assert [p["name"] for p in call("list_projects", {})["result"]] == ["credit-risk"]
    assert call("get_project", {"id": pid})["status"] == "idea"
    done = call(
        "update_project", {"id": pid, "status": "done", "repo_url": "https://github.com/x/credit-risk"}
    )
    assert (done["status"], done["repo_url"]) == ("done", "https://github.com/x/credit-risk")
    assert error("update_project", {"id": pid, "status": "shipped"})
    assert error("get_project", {"id": 999})

    call("add_voice_sample", {"kind": "linkedin_post", "body": "Primeiro post"})
    call("add_voice_sample", {"kind": "linkedin_post", "body": "Segundo post"})
    samples = call("list_voice_samples", {"kind": "linkedin_post", "limit": 1})["result"]
    assert [s["body"] for s in samples] == ["Segundo post"]
    assert error("add_voice_sample", {"kind": "linkedin_post", "body": "   "})


# --- study tracks (feature 11) ----------------------------------------------------------------------


def _cert(conn: sqlite3.Connection) -> int:
    from today.studies import repo as sr

    return sr.upsert_track(conn, NOW, key="CERT", name="Some Cert", kind="certification").id


def test_create_items_with_track_id(conn: sqlite3.Connection):
    tid = _cert(conn)
    (created,) = mcp_server.create_items(conn, [draft("Study", "2026-11-11T09:00", track_id=tid)], NOW, TZ)[
        "created"
    ]
    assert created["track_id"] == tid
    assert get_item(conn, created["id"]).track_id == tid


def test_create_items_with_unknown_track_id_fails(conn: sqlite3.Connection):
    with pytest.raises(ValueError, match="track 999 not found"):
        mcp_server.create_items(conn, [draft("Study", "2026-11-11T09:00", track_id=999)], NOW, TZ)
    assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0


def test_update_item_sets_and_clears_track(conn: sqlite3.Connection):
    tid = _cert(conn)
    (item,) = mcp_server.create_items(conn, [draft("Study", "2026-11-11T09:00")], NOW, TZ)["created"]
    assert mcp_server.update_item(conn, item["id"], NOW, TZ, track_id=tid)["track_id"] == tid
    assert (
        mcp_server.update_item(conn, item["id"], NOW, TZ, title="Study more")["track_id"] == tid
    )  # None keeps
    assert mcp_server.update_item(conn, item["id"], NOW, TZ, track_id=0)["track_id"] is None
    with pytest.raises(ValueError, match="track 999 not found"):
        mcp_server.update_item(conn, item["id"], NOW, TZ, track_id=999)


def test_mcp_list_items_ignores_study_items(conn: sqlite3.Connection):
    tid = _cert(conn)
    drafts = [draft("Study", "2026-11-10T15:00", track_id=tid), draft("Pay rent", "2026-11-10T16:00")]
    mcp_server.create_items(conn, drafts, NOW, TZ)
    assert [i["title"] for i in mcp_server.list_items(conn, NOW, TZ)["today"]] == ["Pay rent"]
    assert [i["title"] for i in mcp_server.get_track(conn, tid, TZ)["open_items"]] == ["Study"]


def test_mcp_study_item_created_without_reminders(conn: sqlite3.Connection):
    when = "2026-11-11T09:00"
    drafts = [draft("A", when, track_id=_cert(conn)), draft("B", when, track_id=1, reminders=[when])]
    created = mcp_server.create_items(conn, drafts, NOW, TZ)["created"]
    assert [i["reminders"] for i in created] == [[], []]


def test_upsert_rejects_duplicate_domain_codes(conn: sqlite3.Connection):
    domains = [mcp_server.DomainIn(code="1", name="a"), mcp_server.DomainIn(code="1", name="b")]
    with pytest.raises(ValueError, match="unique"):
        mcp_server.upsert_track(conn, NOW, TZ, "CERT", "Some Cert", "certification", domains=domains)
    assert mcp_server.list_tracks(conn, "all") == []


def test_mcp_upsert_and_get_track(client: TestClient):
    def call(name: str, arguments: dict):
        result = rpc(client, "tools/call", {"name": name, "arguments": arguments}).json()["result"]
        assert not result.get("isError"), result
        return result["structuredContent"]

    domains = [{"code": "1", "name": "Data", "weight": 28}, {"code": "2", "name": "Models", "weight": 24}]
    track = call(
        "upsert_track",
        {
            "key": "CERT",
            "name": "Some Cert",
            "kind": "certification",
            "target_date": "2027-01-08",
            "domains": domains,
        },
    )
    again = call("upsert_track", {"key": "CERT", "name": "Some Cert", "kind": "certification"})
    assert again["id"] == track["id"] and again["target_date"] == "2027-01-08"

    item = call(
        "create_items", {"items": [{"title": "Mock", "due_at": "2026-11-12T19:00", "track_id": track["id"]}]}
    )
    call("complete_item", {"id": item["created"][0]["id"]})
    call("create_items", {"items": [{"title": "Lab", "due_at": "2026-11-13T19:00", "track_id": track["id"]}]})

    detail = call("get_track", {"id": track["id"]})
    assert (detail["done"], detail["total"]) == (1, 2)
    assert [d["code"] for d in detail["domains"]] == ["1", "2"]
    assert [i["title"] for i in detail["open_items"]] == ["Lab"]
    assert [t["key"] for t in call("list_tracks", {})["result"]] == ["CERT"]
    call("upsert_track", {"key": "CERT", "name": "Some Cert", "kind": "certification", "status": "done"})
    assert call("list_tracks", {})["result"] == []
    assert len(call("list_tracks", {"status": "all"})["result"]) == 1
    error = rpc(client, "tools/call", {"name": "get_track", "arguments": {"id": 999}}).json()["result"]
    assert error["isError"] is True


def test_roadmap_tools_over_mcp(client: TestClient):
    def raw(name: str, arguments: dict) -> dict:
        return rpc(client, "tools/call", {"name": name, "arguments": arguments}).json()["result"]

    def call(name: str, arguments: dict):
        result = raw(name, arguments)
        assert not result.get("isError"), result
        return result["structuredContent"]

    assert call("get_roadmap", {}) == {"stages": [], "next_step": None, "steps": []}
    steps = [
        {"key": "esm-5", "lane": "eng", "kind": "reading", "title": "ESM 5"},
        {"key": "ger-1", "lane": "ml", "kind": "reading", "title": "GER 1", "detail": "Part I"},
    ]
    saved = call("save_stage", {"key": "E1", "title": "Principles", "position": 1, "steps": steps})
    assert saved["next_step"]["key"] == "esm-5"

    assert raw("complete_step", {"key": "esm-5"})["isError"] is True
    done = call("complete_step", {"key": "esm-5", "note": "cohesion"})
    assert done["done_at"] == NOW.astimezone(TZ).isoformat()
    after = call("get_roadmap", {"stage": "E1"})
    assert after["next_step"]["key"] == "ger-1"
    assert (after["stages"][0]["done"], after["stages"][0]["total"]) == (1, 2)
    assert [f["path"] for f in call("export_notes", {})["result"]] == ["notas/E1/esm-5.md"]
    assert call("reopen_step", {"key": "esm-5"})["note_md"] == "cohesion"

    for name, arguments in [
        ("complete_step", {"key": "nope", "note": "x"}),
        ("reopen_step", {"key": "nope"}),
        ("get_roadmap", {"stage": "E9"}),
        ("export_notes", {"stage": "E9"}),
    ]:
        assert raw(name, arguments)["isError"] is True


def test_mcp_list_jobs_shows_when_a_job_closed(conn: sqlite3.Connection):
    from today.jobs import repo as jobs_repo

    first, second = seed_jobs(conn)
    jobs_repo.close_jobs(conn, [first], NOW)

    by_id = {j["id"]: j for j in mcp_server.list_jobs(conn, TZ, status="all", limit=30)}

    assert by_id[first]["closed_at"] == "2026-11-10T09:00:00-03:00"
    assert by_id[second]["closed_at"] is None


def test_get_track_has_latest_attempt_and_counts(conn: sqlite3.Connection):
    from today.studies import notebook as nb
    from today.studies import repo as sr

    tid = sr.upsert_track(
        conn, NOW, key="CERT", name="C", kind="certification", domains=[sr.Domain("1", "D", 28.0)]
    ).id
    detail = mcp_server.get_track(conn, tid, TZ)
    assert detail["latest_attempt"] is None
    assert detail["errors"] == {"by_domain": {}, "by_type": {}, "pending": 0}
    nb.add_attempt(conn, NOW, track_id=tid, source="A", taken_at="2026-11-01", correct=1, total=2)
    nb.add_attempt(conn, NOW, track_id=tid, source="B", taken_at="2026-11-20", correct=2, total=2)
    nb.add_error(conn, NOW, track_id=tid, origin="B", task="1.1", rule="r", error_type="trap")
    detail = mcp_server.get_track(conn, tid, TZ)
    assert detail["latest_attempt"]["source"] == "B"
    assert detail["errors"]["by_type"] == {"trap": 1}


def test_mcp_attempts_and_errors_round_trip(client: TestClient):
    def call(name: str, arguments: dict):
        result = rpc(client, "tools/call", {"name": name, "arguments": arguments}).json()["result"]
        assert not result.get("isError"), result
        return result["structuredContent"]

    def error(name: str, arguments: dict) -> str:
        result = rpc(client, "tools/call", {"name": name, "arguments": arguments}).json()["result"]
        assert result.get("isError") is True
        return result["content"][0]["text"]

    domains = [{"code": c, "name": f"D{c}"} for c in "1234"]
    tid = call("upsert_track", {"key": "CERT", "name": "C", "kind": "certification", "domains": domains})[
        "id"
    ]
    by_domain = {"1": [1, 5], "2": [4, 5], "3": [5, 5], "4": [2, 5]}
    args = {"track_id": tid, "source": "Diagnostic", "taken_at": "2026-11-26", "correct": 12, "total": 20}
    first = call("add_attempt", {**args, "by_domain": by_domain})
    again = call("add_attempt", {**args, "by_domain": by_domain, "scaled": 650})
    assert first["id"] == again["id"] and again["scaled"] == 650
    assert [a["by_domain"]["1"] for a in call("list_attempts", {"track_id": tid})["result"]] == [[1, 5]]
    assert "domain" in error("add_attempt", {**args, "by_domain": {"9": [1, 5]}})

    e = call(
        "add_error",
        {"track_id": tid, "origin": "Diagnostic", "task": "4.2", "rule": "Spot", "attempt_id": first["id"],
         "chosen": "Savings Plans", "error_type": "knowledge"},
    )  # fmt: skip
    assert (e["domain"], e["reviewed"]) == ("4", False)
    updated = call("update_error", {"id": e["id"], "correct_answer": "Managed Spot training"})
    assert updated["correct_answer"] == "Managed Spot training" and updated["chosen"] == "Savings Plans"
    assert "required" in error("add_error", {"track_id": tid, "origin": "x", "task": "1.1", "rule": " "})
    assert call("set_error_reviewed", {"id": e["id"]})["reviewed"] is True
    assert call("list_errors", {"track_id": tid, "reviewed": False})["result"] == []
    assert [x["task"] for x in call("list_errors", {"track_id": tid, "task": "4.2"})["result"]] == ["4.2"]
    assert call("set_error_reviewed", {"id": e["id"], "reviewed": False})["reviewed"] is False
    assert "not found" in error("update_error", {"id": 999, "rule": "x"})


# --- project boards and notes (feature 12) ----------------------------------------------------------


def _tools(client: TestClient):
    def call(name: str, arguments: dict):
        result = rpc(client, "tools/call", {"name": name, "arguments": arguments}).json()["result"]
        assert not result.get("isError"), result
        return result["structuredContent"]

    def fails(name: str, arguments: dict) -> bool:
        result = rpc(client, "tools/call", {"name": name, "arguments": arguments}).json()["result"]
        return bool(result.get("isError"))

    return call, fails


def test_mcp_creates_project_and_cards(client: TestClient):
    call, fails = _tools(client)
    project = call("create_project", {"name": "Figurinha", "repo_url": "https://github.com/x/figurinha"})
    assert (project["status"], project["repo_url"]) == ("active", "https://github.com/x/figurinha")
    assert call("create_project", {"name": "Ideia", "idea_md": "algo"})["status"] == "idea"
    pid = project["id"]

    new = [{"title": "Animação", "tags": ["Jogo"]}, {"title": "Uniformes", "description": "Escolher o time"}]
    added = call("add_cards", {"project_id": pid, "cards": new})["result"]
    assert [(c["title"], c["stage"], c["tags"]) for c in added] == [
        ("Animação", "backlog", ["jogo"]),
        ("Uniformes", "backlog", []),
    ]
    first, second = (c["id"] for c in added)
    call("add_cards", {"project_id": pid, "cards": [{"title": "Texto"}], "stage": "doing"})
    moved = call("update_card", {"id": second, "stage": "doing", "position": 2, "tags": ["jogo", "ui"]})
    assert (moved["stage"], moved["tags"]) == ("doing", ["jogo", "ui"])
    assert moved["description"] == "Escolher o time"  # what is not passed stays
    assert datetime.fromisoformat(moved["stage_at"]) == client.app.state.clock()  # same instant, local time
    board = call("get_project", {"id": pid})
    assert board["tags"] == ["jogo", "ui"]
    assert [(c["stage"], c["title"]) for c in board["cards"]] == [
        ("backlog", "Animação"),
        ("doing", "Texto"),
        ("doing", "Uniformes"),
    ]
    assert call("update_card", {"id": second, "tags": [], "description": ""})["tags"] == []
    call("delete_card", {"id": first})
    assert call("delete_project", {"id": pid}) == {"deleted": pid}
    assert fails("get_project", {"id": pid}) and fails("delete_project", {"id": pid})
    pid = call("create_project", {"name": "Outro"})["id"]
    second = call("add_cards", {"project_id": pid, "cards": [{"title": "x"}]})["result"][0]["id"]

    assert fails("create_project", {"name": " "})
    assert fails("add_cards", {"project_id": 999, "cards": [{"title": "x"}]})
    assert fails("add_cards", {"project_id": pid, "cards": [{"title": "x"}], "stage": "inbox"})
    assert fails("add_cards", {"project_id": pid, "cards": [{"title": " "}]})
    assert fails("add_cards", {"project_id": pid, "cards": []})
    assert fails("update_card", {"id": second})
    assert fails("update_card", {"id": 999, "stage": "done"})
    assert fails("delete_card", {"id": 999})


def test_mcp_card_dates(client: TestClient):
    call, fails = _tools(client)  # now: Tue 10 Nov 2026, 09:00 in Fortaleza
    pid = call("create_project", {"name": "Geral"})["id"]
    new = {"project_id": pid, "cards": [{"title": "a"}], "stage": "done"}
    (a,) = call("add_cards", {**new, "date": "2026-11-05"})["result"]
    assert a["stage_at"] == "2026-11-05T12:00:00-03:00"
    (b,) = call("add_cards", new)["result"]
    assert b["stage_at"].startswith("2026-11-10T09:00:00") and b["stage_at"].endswith("-03:00")

    def day(**changes) -> str:
        return call("update_card", {"id": b["id"], **changes})["stage_at"][:16]

    assert day(date="2026-11-06T22:30") == "2026-11-06T22:30"
    assert day(title="kept") == "2026-11-06T22:30"
    assert day(stage="doing") == "2026-11-10T09:00"
    assert day(stage="done", date="2026-11-07") == "2026-11-07T12:00"
    assert day(date="2026-11-10") == "2026-11-10T09:00"  # today, before noon: not in the future
    for bad in ("2026-11-11", "yesterday", "", "0001-01-01T00:00Z", "1999-12-31"):
        assert fails("update_card", {"id": b["id"], "date": bad}), bad
        assert fails("add_cards", {**new, "date": bad}), bad
    assert len(call("get_project", {"id": pid})["cards"]) == 2


def test_mcp_get_project_filters_like_the_board(client: TestClient):
    call, fails = _tools(client)
    pid = call("create_project", {"name": "Geral"})["id"]
    for title, date, stage, tags in (
        ("a", "2026-11-05", "done", ["bug"]),
        ("b", "2026-11-06T23:30", "done", []),
        ("c", "2026-11-07", "doing", ["bug"]),
    ):
        new = [{"title": title, "tags": tags}]
        call("add_cards", {"project_id": pid, "cards": new, "stage": stage, "date": date})

    def shown(**filters) -> str:
        return "".join(sorted(c["title"] for c in call("get_project", {"id": pid, **filters})["cards"]))

    assert shown() == "abc"
    assert shown(date_from="2026-11-06") == "b"  # one day, in the owner's time zone
    assert shown(date_from="2026-11-05", date_to="2026-11-06") == "ab"
    assert shown(date_from="2026-11-07", date_to="2026-11-06") == "bc"
    assert shown(date_to="2026-11-05") == "a"
    assert shown(tag="#Bug") == "ac" and shown(tag="bug", stage="doing") == "c" and shown(tag="nope") == ""
    assert call("get_project", {"id": pid, "tag": "nope"})["tags"] == ["bug"]  # still every tag of the board
    assert fails("get_project", {"id": pid, "date_from": "x"})
    assert fails("get_project", {"id": pid, "stage": "x"})


def test_mcp_places_a_card_below_another(client: TestClient):
    """What dragging does. A position would be wrong after reading the board with a filter."""
    call, _ = _tools(client)
    pid = call("create_project", {"name": "Geral"})["id"]
    new = [{"title": t, "tags": ["bug"] if t in "be" else []} for t in "abcde"]
    a, b, *_, e = (c["id"] for c in call("add_cards", {"project_id": pid, "cards": new})["result"])

    def order() -> str:
        return "".join(c["title"] for c in call("get_project", {"id": pid})["cards"])

    call("update_card", {"id": a, "after": e})
    assert order() == "bcdea"
    call("update_card", {"id": e, "after": 0})
    assert order() == "ebcda"
    call("update_card", {"id": a, "after": b, "position": None})
    assert order() == "ebacd"


def test_mcp_update_many_cards(client: TestClient):
    call, fails = _tools(client)
    pid = call("create_project", {"name": "Geral"})["id"]
    new = [{"title": t, "description": "text", "tags": ["old", "x"]} for t in "abcd"]
    a, b, c, d = (card["id"] for card in call("add_cards", {"project_id": pid, "cards": new})["result"])

    changes = {"stage": "done", "date": "2026-11-05", "add_tags": ["New"], "remove_tags": ["old"]}
    updated = call("update_cards", {"ids": [c, a, c], **changes})["result"]
    assert [(x["id"], x["tags"], x["description"]) for x in updated] == [
        (c, ["new", "x"], "text"),
        (a, ["new", "x"], "text"),
    ]
    board = call("get_project", {"id": pid})["cards"]
    assert [(x["title"], x["stage"], x["stage_at"][:10]) for x in board] == [
        ("b", "backlog", "2026-11-10"),
        ("d", "backlog", "2026-11-10"),
        ("c", "done", "2026-11-05"),
        ("a", "done", "2026-11-05"),
    ]
    assert call("update_cards", {"ids": [b], "remove_tags": [f"t{i}" for i in range(11)]})["result"][0][
        "tags"
    ]
    assert fails("update_cards", {"ids": [b, 999], "stage": "done"})
    assert fails("update_cards", {"ids": [b, d], "add_tags": [f"t{i}" for i in range(10)]})
    assert fails("update_cards", {"ids": [b]}) and fails("update_cards", {"ids": [], "stage": "done"})
    assert call("get_project", {"id": pid})["cards"] == board  # all or nothing


def test_mcp_notes_roundtrip(client: TestClient):
    call, fails = _tools(client)
    note = call("create_note", {"body": " Hachibu\n- Tela de treino "})
    assert note["body"] == "Hachibu\n- Tela de treino"
    assert call("update_note", {"id": note["id"], "body": "Hachibu"})["body"] == "Hachibu"
    assert [n["body"] for n in call("list_notes", {})["result"]] == ["Hachibu"]
    assert fails("update_note", {"id": note["id"], "body": " "})
    assert fails("update_note", {"id": 999, "body": "x"})
    assert call("delete_note", {"id": note["id"]}) == {"deleted": note["id"]}
    assert call("list_notes", {})["result"] == []
    assert fails("delete_note", {"id": note["id"]})
