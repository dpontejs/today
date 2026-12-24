"""Layout checks in a real browser (headless Chromium via Playwright).

Unit tests render HTML but never lay it out, so a panel whose bottom sits under the fold or a row that pushes
the page sideways passes them. These tests serve the app with fake data and measure the rendered pages at a
phone and a desktop size. Setup once per machine: `uv run playwright install chromium`."""

import socket
import threading
import time
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
import uvicorn
from argon2 import PasswordHasher
from conftest import PASSPHRASE
from playwright.sync_api import Page, sync_playwright

from today.app import create_app
from today.config import Settings
from today.items.repo import ItemIn, insert_item, mark_done
from today.projects import cards
from today.projects import repo as projects_repo
from today.studies import notebook as nb
from today.studies import repo as sr
from today.studies import roadmap

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
PHONE = (390, 844)
DESKTOPS = [(1280, 720), (1459, 991), (1920, 1080)]
LONG = "Manage Deployment Infrastructure (1h) + Provision and Configure Resources (1h30) + Orchestration"


def _seed(conn) -> dict:
    domains = [sr.Domain(str(i), f"Domain {i} with a fairly long official name", 25.0) for i in range(1, 5)]
    cert = sr.upsert_track(
        conn,
        NOW,
        key="CERT",
        name="Some Professional Certification - Associate (XYZ-C02)",
        kind="certification",
        target_date="2027-01-08",
        domains=domains,
    )
    sr.upsert_track(
        conn, NOW, key="BOOK", name="A Technical Book With A Rather Long Title (Author)", kind="book"
    )
    for i in range(24):
        item = insert_item(
            conn, ItemIn(title=f"Block {i}: {LONG}", due_at=NOW + timedelta(days=i)), NOW, track_id=cert.id
        )
        if i < 4:
            mark_done(conn, item.id, NOW)
    nb.add_attempt(
        conn,
        NOW,
        track_id=cert.id,
        source="Diagnostic",
        taken_at="2026-11-26",
        correct=12,
        total=20,
        by_domain={"1": [1, 5], "2": [4, 5], "3": [5, 5], "4": [2, 5]},
    )
    for task in ("1.1", "1.2", "4.2"):
        nb.add_error(conn, NOW, track_id=cert.id, origin="Diagnostic", task=task, rule=LONG, scenario=LONG)
    for n in (1, 2):
        steps = [
            roadmap.StepIn(f"s{n}-{i}", "eng" if i % 2 else "ml", "deliverable", f"Step {i}: {LONG}", LONG)
            for i in range(6)
        ]
        roadmap.save_stage(conn, NOW, f"E{n}", LONG, n, steps)
    project = projects_repo.create_project(conn, "some-project", LONG * 3, NOW)
    board = projects_repo.create_project(conn, "Project with only a board", "", NOW)
    for stage, n in (("backlog", 12), ("doing", 3), ("done", 2)):
        new = [cards.NewCard(f"{stage} {i}: {LONG}", tags=["api", "a longer tag"][: i % 3]) for i in range(n)]
        cards.add_cards(conn, board, [*new, cards.NewCard("x" * 120, "Text", ["y" * 30])], NOW, stage)
    for i in range(8):
        projects_repo.create_project(conn, f"Another project {i}", "", NOW)
    return {"track": cert.id, "project": project, "board": board, "conn": conn}


@pytest.fixture(scope="module")
def server(tmp_path_factory):

    settings = Settings(
        db_path=tmp_path_factory.mktemp("browser") / "today.db",
        passphrase_hash=PasswordHasher().hash(PASSPHRASE),
        session_secret="test-secret",
        tz=ZoneInfo("America/Fortaleza"),
        cookie_secure=False,
    )
    app = create_app(settings)
    app.state.clock = lambda: NOW
    app.state.extractor = None
    ids = _seed(app.state.conn)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    threading.Thread(target=srv.run, daemon=True).start()
    while not srv.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}", ids
    srv.should_exit = True


@pytest.fixture(scope="module")
def page(server):
    base, _ = server
    with sync_playwright() as p:
        browser = p.chromium.launch()
        pg = browser.new_page()
        pg.goto(base + "/login")
        pg.fill('input[name="passphrase"]', PASSPHRASE)
        pg.press('input[name="passphrase"]', "Enter")
        pg.wait_for_url(base + "/")
        yield pg
        browser.close()


def _open(page: Page, url: str, size: tuple[int, int]) -> None:
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.goto(url)


def _paths(ids: dict) -> list[str]:
    return [
        "/",
        "/calendar",
        "/notes",
        "/jobs",
        "/projects/new",
        f"/projects/{ids['project']}/about",
        f"/projects/{ids['board']}",
        f"/projects/{ids['board']}?tag=api",
        f"/projects/{ids['board']}/cards/1",
        "/studies",
        "/studies/tracks",
        f"/studies/{ids['track']}",
    ]


@pytest.mark.parametrize("size", [PHONE, *DESKTOPS], ids=lambda s: f"{s[0]}x{s[1]}")
def test_no_page_overflows_sideways(server, page: Page, size):
    base, ids = server
    for path in _paths(ids):
        _open(page, base + path, size)
        overflow = page.evaluate("() => document.documentElement.scrollWidth - innerWidth")
        assert overflow <= 0, f"{path} at {size} is {overflow}px wider than the viewport"


@pytest.mark.parametrize("size", [PHONE, *DESKTOPS], ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("kind", ["studies", "projects"])
def test_detail_actions_reachable(server, page: Page, size, kind):
    """Scroll every scrollable box and the page to the end: the actions must end inside the viewport."""
    base, ids = server
    path = {"studies": "studies/{track}", "projects": "projects/{project}/about"}[kind]
    _open(page, f"{base}/{path.format(**ids)}", size)
    bottom, height = page.evaluate(
        """() => {
          const boxes = document.querySelectorAll('.split-detail, .split-list');
          for (const el of boxes) el.scrollTop = el.scrollHeight;
          window.scrollTo(0, document.documentElement.scrollHeight);
          return [document.querySelector('.job-actions').getBoundingClientRect().bottom, innerHeight];
        }"""
    )
    assert bottom <= height, f"/{kind} at {size}: actions end at {bottom:.0f}px, viewport is {height}px"


@pytest.mark.parametrize("size", DESKTOPS, ids=lambda s: f"{s[0]}x{s[1]}")
def test_desktop_detail_panel_ends_at_the_viewport(server, page: Page, size):
    base, ids = server
    _open(page, f"{base}/studies/{ids['track']}", size)
    bottom, height = page.evaluate(
        "() => [document.querySelector('.split-detail').getBoundingClientRect().bottom, innerHeight]"
    )
    assert bottom <= height + 1, f"detail panel ends at {bottom:.0f}px, viewport is {height}px"


@pytest.mark.parametrize("size", [PHONE, DESKTOPS[0]], ids=lambda s: f"{s[0]}x{s[1]}")
def test_completing_study_item_updates_progress_and_keeps_scroll(server, page: Page, size):
    base, ids = server
    _open(page, f"{base}/studies/{ids['track']}", size)
    scroll = "() => document.querySelector('.split-detail').scrollTop + scrollY"
    button = page.locator("#study-items .check:not(.is-checked)").nth(10)
    item_id = button.locator("xpath=..").get_attribute("id")
    button.scroll_into_view_if_needed()
    before = page.evaluate(scroll)
    assert before > 0

    button.click()
    page.locator("#study-progress", has_text="5/24").wait_for()
    page.locator("#study-tracks", has_text="5/24").wait_for(state="attached")
    assert abs(page.evaluate(scroll) - before) < 100

    page.locator(f"#{item_id} .check.is-checked").click()
    page.locator("#study-progress", has_text="4/24").wait_for()


def test_second_study_item_completed_during_refresh_is_not_lost(server, page: Page):
    """Slow network: the refresh started by A lands (without B) while B's POST is still in flight."""
    base, ids = server
    url = f"{base}/studies/{ids['track']}"
    _open(page, url, PHONE)
    progress = page.locator("#study-progress")
    rows = page.locator("#study-items .row:not(.row-done)")
    a, b = (page.locator(f"#{rows.nth(i).get_attribute('id')} .check") for i in (0, 1))
    b_path = b.get_attribute("hx-post")
    hold, held = {url, base + b_path}, {}

    def handler(route) -> None:  # hold the first request to each url, let the others through
        if route.request.url in hold:
            hold.remove(route.request.url)
            held[route.request.url] = route
        else:
            route.continue_()

    def wait_held(key: str):
        for _ in range(250):
            if key in held:
                return held[key]
            page.wait_for_timeout(20)
        raise AssertionError(f"{key} was never requested")

    page.route("**/*", handler)
    try:
        a.click()
        refresh = wait_held(url)
        without_b = refresh.fetch()
        b.click()
        post_b = wait_held(base + b_path)
        refresh.fulfill(response=without_b)
        progress.filter(has_text="5/24").wait_for(timeout=3000)
        post_b.continue_()
        progress.filter(has_text="6/24").wait_for(timeout=3000)
    finally:
        page.unroute("**/*")
        for button in (a, b):  # the server is shared by the module: leave the items open again
            page.request.post(base + button.get_attribute("hx-post").replace("/done", "/reopen"))


# --- project board -----------------------------------------------------------------------------------


@pytest.fixture
def board(server, page: Page):
    """A fresh board: backlog a..t (20), doing x, y; opened on the desktop."""
    base, ids = server
    conn = ids["conn"]
    project = projects_repo.create_project(conn, "Fresh", "", NOW)
    cards.add_cards(conn, project, [cards.NewCard(c) for c in "xy"], NOW, "doing")
    new = [cards.NewCard(c, tags=["api"] if c in "ac" else []) for c in "abcdefghijklmnopqrst"]
    cards.add_cards(conn, project, new, NOW)
    _open(page, f"{base}/projects/{project}", DESKTOPS[0])
    yield lambda stage: "".join(c.title for c in cards.list_cards(conn, project) if c.stage == stage)
    projects_repo.delete_project(conn, project)


def _card(page: Page, title: str):
    return page.locator(".card", has=page.get_by_text(title, exact=True))


def _shown(page: Page, stage: str, expected: str) -> None:
    """Wait for the answer of the server to be on the page, not only the dragged element."""
    page.wait_for_function(
        """([stage, expected]) => !document.querySelector('.htmx-request') &&
           [...document.querySelectorAll(`#cards-${stage} .card > a`)].map(a => a.textContent).join('')
             === expected""",
        arg=[stage, expected],
    )


def test_drag_a_card_between_and_inside_columns(page: Page, board):
    _card(page, "b").drag_to(_card(page, "y"), target_position={"x": 20, "y": 4})
    _shown(page, "doing", "xby")
    page.wait_for_function("() => document.querySelector('#stage-doing span').textContent === '3'")
    assert board("doing") == "xby" and board("backlog") == "acdefghijklmnopqrst"

    _card(page, "x").drag_to(page.locator("#cards-doing"), target_position={"x": 20, "y": 400})
    _shown(page, "doing", "byx")
    page.wait_for_timeout(200)
    assert board("doing") == "byx"

    _card(page, "y").drag_to(page.locator("#cards-done"))  # an empty column
    _shown(page, "done", "y")
    page.wait_for_function("() => document.querySelector('#stage-done span').textContent === '1'")
    assert board("done") == "y"


def test_card_goes_back_when_the_move_fails_or_is_dropped_outside(page: Page, board):
    page.route("**/move", lambda route: route.abort())
    _card(page, "b").drag_to(_card(page, "y"))
    _shown(page, "doing", "xy")
    page.unroute("**/move")
    _card(page, "b").drag_to(page.locator(".project-tabs"))
    _shown(page, "backlog", "abcdefghijklmnopqrst")
    _card(page, "b").drag_to(_card(page, "x"), target_position={"x": 20, "y": 4})  # and it still works
    page.wait_for_function("() => document.querySelector('#stage-doing span').textContent === '3'")
    assert board("doing") == "bxy"


def test_open_edit_and_move_a_card(page: Page, board):
    column = "() => document.querySelector('#cards-backlog').scrollTop"
    _card(page, "r").scroll_into_view_if_needed()
    before, entries = page.evaluate(column), page.evaluate("() => history.length")
    assert before > 0
    _card(page, "r").click()
    page.wait_for_function("() => document.activeElement.id === 'drawer-title'")
    page.fill("#card-description", "Details")
    page.click("#drawer [data-pick=api]")
    assert page.input_value("#card-tags") == "api"
    page.click("#drawer .btn-accent")
    page.locator(".drawer").wait_for(state="detached")
    assert _card(page, "r").locator(".tag-chip").inner_text() == "api"
    assert abs(page.evaluate(column) - before) < 5
    page.wait_for_function("() => document.activeElement.textContent === 'r'")

    _card(page, "r").click()
    page.click("#drawer button[value=doing]")
    page.locator(".drawer").wait_for(state="detached")
    _shown(page, "doing", "rxy")
    assert page.evaluate("() => history.length") == entries


def test_drafts_survive_other_actions_and_are_not_dropped_silently(page: Page, board):
    page.click(".column-add summary >> nth=0")
    page.fill("#add-backlog", "typed but not sent")
    _card(page, "c").click()
    page.fill("#card-description", "not saved")
    _card(page, "b").drag_to(_card(page, "a"), target_position={"x": 20, "y": 4})
    page.wait_for_function("() => document.querySelector('#cards-backlog .card > a').textContent === 'b'")
    page.wait_for_timeout(200)
    assert page.input_value("#add-backlog") == "typed but not sent"
    assert page.locator("#add-backlog").is_visible()
    assert page.input_value("#card-description") == "not saved"

    asked = []
    page.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    assert asked and page.input_value("#card-description") == "not saved"
    page.once("dialog", lambda d: d.accept())
    page.click("#drawer-close")
    page.locator(".drawer").wait_for(state="detached")


def test_card_refused_by_the_server_goes_back(page: Page, board):
    def refuse(status: int):
        return lambda route: route.fulfill(status=status, body="no")

    for status in (404, 500):
        page.route("**/move", refuse(status))
        _card(page, "b").drag_to(_card(page, "y"))
        _shown(page, "doing", "xy")
        _shown(page, "backlog", "abcdefghijklmnopqrst")
        page.unroute("**/move")


def test_text_refused_by_the_server_is_still_a_draft(page: Page, board):
    page.click(".column-add summary >> nth=0")
    page.fill("#add-backlog", "y" * 501)
    page.click(".column-add .btn-accent >> nth=0")
    page.locator("#add-err").wait_for()
    _card(page, "b").drag_to(_card(page, "a"), target_position={"x": 20, "y": 4})
    page.wait_for_function("() => document.querySelector('#cards-backlog .card > a').textContent === 'b'")
    page.locator("#add-err").wait_for(state="detached")
    page.wait_for_timeout(200)
    assert page.input_value("#add-backlog") == "y" * 501
    page.fill("#add-backlog", "")

    _card(page, "c").click()
    page.fill("#card-description", "long text")
    page.fill("#card-tags", "t" * 31)
    page.click("#drawer .btn-accent")
    page.locator("#card-err").wait_for()
    asked = []
    page.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)
    assert asked and page.input_value("#card-description") == "long text"


def test_filter_and_tabs_ask_before_dropping_text(page: Page, board):
    _card(page, "c").click()
    page.fill("#card-description", "not saved")
    for link in (".board-filter >> text=api", ".project-tabs a >> nth=0", ".nav-area[href='/studies']"):
        asked = []
        page.once("dialog", lambda d, asked=asked: (asked.append(d.type), d.dismiss()))
        page.click(link, no_wait_after=True)
        page.wait_for_timeout(300)
        assert asked, link
        assert page.input_value("#card-description") == "not saved"


def test_back_button_shows_the_board_as_it_is(page: Page, board):
    page.click(".board-filter >> text=api")
    _shown(page, "backlog", "ac")
    _card(page, "a").drag_to(page.locator("#cards-done"))
    page.wait_for_function("() => document.querySelector('#stage-done span').textContent === '1'")
    page.go_back()
    _shown(page, "backlog", "bcdefghijklmnopqrst")
    _shown(page, "done", "a")


def test_late_evaluation_does_not_replace_the_page_in_use(server, page: Page, board):
    held = []
    page.route("**/evaluate", lambda route: held.append(route))
    board_url = page.url
    page.click(".board-about")
    page.fill("#idea-edit", "An idea")
    page.evaluate("() => document.querySelector('#idea-edit').form.querySelector('button').disabled = false")
    page.click(".project-page form[action$=evaluate] button")
    page.click(".project-page > .link-button")
    page.locator("#board").wait_for()
    page.click(".column-add summary >> nth=0")
    page.fill("#add-backlog", "typed while it evaluates")
    with page.expect_response(lambda r: r.url.endswith("/about")):
        held[0].continue_()
    page.wait_for_timeout(300)
    page.unroute("**/evaluate")
    assert page.url == board_url
    assert page.input_value("#add-backlog") == "typed while it evaluates"


def test_filter_by_tag_and_add_with_it(page: Page, board):
    page.click(".board-filter >> text=api")
    _shown(page, "backlog", "ac")
    page.click(".column-add summary >> nth=0")
    page.fill("#add-backlog", "- one\n- two")
    page.click(".column-add .btn-accent >> nth=0")
    _shown(page, "backlog", "onetwoac")
    assert "tag=api" in page.url
    page.click(".board-filter >> text=/^(all|todas)$/")
    _shown(page, "backlog", "onetwoabcdefghijklmnopqrst")

    page.click(".column-add summary >> nth=0")
    page.fill("#add-backlog", "y" * 501)
    page.click(".column-add .btn-accent >> nth=0")
    page.locator("#add-err").wait_for()
    assert page.input_value("#add-backlog") == "y" * 501


def test_phone_swipes_between_columns_and_moves_from_the_card(page: Page, board):
    page.set_viewport_size({"width": PHONE[0], "height": PHONE[1]})
    assert page.evaluate(
        "() => { const c = document.querySelector('#columns'); return c.scrollWidth > c.clientWidth }"
    )
    _card(page, "b").click()
    button = page.locator("#drawer button[value=done]")
    button.scroll_into_view_if_needed()
    button.click()  # fails if the bottom bar covers it
    _shown(page, "done", "b")


def test_plus_creates_a_project_and_opens_its_board(server, page: Page):
    base, ids = server
    _open(page, f"{base}/projects/{ids['board']}", PHONE)
    page.locator(".project-add").click()
    page.fill("#project-name", "Brand new")
    page.press("#project-name", "Enter")
    tab = page.locator(".project-tabs a[aria-current=page]", has_text="Brand new")
    tab.wait_for()
    box = tab.bounding_box()
    assert box["x"] >= 0 and box["x"] + box["width"] <= PHONE[0], "the open project's tab is out of sight"


@pytest.mark.parametrize("size", [PHONE, DESKTOPS[0]], ids=lambda s: f"{s[0]}x{s[1]}")
def test_areas_tabs_and_language_visible(server, page: Page, size):
    base, ids = server
    for path in _paths(ids):
        _open(page, base + path, size)
        assert page.locator(".nav-area:visible").count() == 4, path
        assert page.locator("a[href^='/lang/']:visible").count() == 1, path
        if path in ("/", "/calendar", "/notes"):
            assert page.locator("a[href='/calendar']:visible").count() == 1, path


def test_going_to_today_from_a_boosted_page_loads_its_scripts(server, page: Page):
    """hx-boost swaps only the body: through it, Today would open without capture.js and push.js."""
    base, ids = server
    _open(page, f"{base}/projects/{ids['board']}", PHONE)
    page.click(".nav-area[href='/']")
    page.wait_for_url(base + "/")
    page.locator(".date-numeral").wait_for()
    assert page.locator("head script[src^='/static/capture.js']").count() == 1


@pytest.mark.parametrize("width", [320, 390, 700])
def test_phone_language_switch_is_tappable_and_stays_in_the_column(server, page: Page, width):
    base, ids = server
    edges = set()
    for path in _paths(ids):
        _open(page, base + path, (width, 800))
        box = page.locator(".nav-top a[href^='/lang/']").bounding_box()
        assert box["width"] >= 44 and box["height"] >= 44, path
        edges.add(round(box["x"] + box["width"]))
    assert len(edges) == 1, f"the switch moves between pages: {edges}"


def test_delete_project_asks_first(server, page: Page, board):
    board_url = page.url
    _open(page, f"{board_url}/about", PHONE)
    page.once("dialog", lambda d: d.dismiss())
    page.click("form[action$='/delete'] button")
    page.wait_for_timeout(200)
    assert page.request.get(board_url).status == 200

    page.once("dialog", lambda d: d.accept())
    page.click("form[action$='/delete'] button")
    page.locator("#board").wait_for()
    assert page.request.get(board_url, max_redirects=0).status == 303


@pytest.mark.parametrize("size", [PHONE, DESKTOPS[0]], ids=lambda s: f"{s[0]}x{s[1]}")
def test_filter_by_date_with_a_tag(page: Page, board, size):
    page.set_viewport_size({"width": size[0], "height": size[1]})
    page.click(".board-filter >> text=api")
    _shown(page, "backlog", "ac")
    page.click(".board-dates summary")
    page.fill("#date-from", "2026-11-29")
    page.click(".board-dates button")
    _shown(page, "backlog", "")
    page.fill("#date-to", "2026-11-30")  # the form stays open while there is a filter
    page.click(".board-dates button")
    _shown(page, "backlog", "ac")
    assert page.evaluate("() => document.documentElement.scrollWidth - innerWidth") <= 0
    page.click(".board-dates a")
    _shown(page, "backlog", "ac")
    assert page.url.endswith("?tag=api")


def test_dates_not_applied_yet_survive_a_drag(page: Page, board):
    page.click(".board-dates summary")
    page.fill("#date-from", "2026-11-29")
    _card(page, "b").drag_to(_card(page, "x"), target_position={"x": 20, "y": 4})
    page.wait_for_function("() => document.querySelector('#stage-doing span').textContent === '3'")
    page.wait_for_timeout(200)
    assert page.input_value("#date-from") == "2026-11-29" and page.locator("#date-from").is_visible()
    page.click(".board-dates button")  # and filtering does not ask about discarding the dates
    page.wait_for_url("**from=2026-11-29**")


def test_step_note_survives_closing_the_app_until_it_is_saved(server, page: Page):
    base, _ = server
    _open(page, base + "/studies", PHONE)
    page.fill("#now textarea", "half a thought")
    _open(page, base + "/notes", PHONE)
    _open(page, base + "/studies", PHONE)
    assert page.input_value("#now textarea") == "half a thought"

    page.click("#now .btn-accent")
    page.locator("#now-title", has_text="Step 1").wait_for()
    assert page.input_value("#now textarea") == ""
    assert page.evaluate("() => Object.keys(localStorage).filter(k => k.startsWith('draft:'))") == []


def test_link_to_a_finished_step_can_open_its_note(server, page: Page):
    base, ids = server
    roadmap.complete(ids["conn"], NOW, "s2-3", note="written before")
    _open(page, base + "/studies", DESKTOPS[0])
    page.locator("#done-today a", has_text="Step 3").click()
    page.locator("#step-s2-3 summary").click()
    assert page.locator("#step-s2-3 textarea").is_visible()
    assert page.input_value("#step-s2-3 textarea") == "written before"
