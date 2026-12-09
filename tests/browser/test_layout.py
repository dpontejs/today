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

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
PHONE = (390, 844)
DESKTOPS = [(1280, 720), (1459, 991), (1920, 1080)]
LONG = "Manage Deployment Infrastructure (1h) + Provision and Configure Resources (1h30) + Orchestration"


def _seed(conn) -> dict[str, int]:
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
    project = projects_repo.create_project(conn, "some-project", LONG * 3, NOW)
    board = projects_repo.create_project(conn, "Project with only a board", "", NOW)
    for stage, n in (("inbox", 12), ("next", 3), ("done", 2)):
        cards.add_cards(conn, board, [f"{stage} {i}: {LONG}" for i in range(n)] + ["x" * 120], NOW, stage)
    return {"track": cert.id, "project": project, "board": board}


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


def _paths(ids: dict[str, int]) -> list[str]:
    return [
        "/",
        "/calendar",
        "/notes",
        "/jobs",
        "/projects",
        f"/projects/{ids['project']}",
        f"/projects/{ids['board']}",
        "/studies",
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
@pytest.mark.parametrize("kind", ["studies", "projects", "board"])
def test_detail_actions_reachable(server, page: Page, size, kind):
    """Scroll every scrollable box and the page to the end: the actions must end inside the viewport."""
    base, ids = server
    path = {"studies": "studies/{track}", "projects": "projects/{project}", "board": "projects/{board}"}[kind]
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


@pytest.mark.parametrize("size", [PHONE, DESKTOPS[0]], ids=lambda s: f"{s[0]}x{s[1]}")
def test_moving_a_card_keeps_scroll_and_history(server, page: Page, size):
    base, ids = server
    _open(page, f"{base}/projects/{ids['board']}", size)
    scroll = "() => document.querySelector('.split-detail').scrollTop + scrollY"
    card = page.locator(".card-inbox").nth(9)
    card_id = card.get_attribute("id")
    button = card.locator(".card-go").first
    button.scroll_into_view_if_needed()
    before, entries = page.evaluate(scroll), page.evaluate("() => history.length")
    assert before > 0

    button.click()
    page.locator(f"#{card_id}.card-next").wait_for()
    assert abs(page.evaluate(scroll) - before) < 150
    assert page.evaluate("() => history.length") == entries

    page.locator(f"#{card_id} button[value=inbox]").click()
    page.locator(f"#{card_id}.card-inbox").wait_for()


def test_adding_a_pasted_list_and_a_rejected_one(server, page: Page):
    base, ids = server
    _open(page, f"{base}/projects/{ids['project']}", DESKTOPS[0])
    page.fill("#cards-text", "- one\n- two")
    page.click("#board .btn-accent")
    page.locator(".card-inbox", has_text="two").wait_for()
    assert page.input_value("#cards-text") == ""

    page.fill("#cards-text", "y" * 501)
    page.click("#board .btn-accent")
    page.locator("#cards-err").wait_for()
    assert page.input_value("#cards-text") == "y" * 501
    assert page.locator(".card").count() == 2


def test_board_action_keeps_drafts_and_focus(server, page: Page):
    base, ids = server
    _open(page, f"{base}/projects/{ids['board']}", DESKTOPS[0])
    inbox = page.locator(".card-inbox")
    edited, moved = (inbox.nth(i).get_attribute("id") for i in (0, 3))
    page.fill("#cards-text", "typed but not sent")
    page.click(f"#{edited} summary")
    page.fill(f"#{edited} textarea", "edited but not saved")

    up = page.locator(f"#{moved} .card-up")
    for place in (2, 1):  # twice in a row from the keyboard, without finding the button again
        if place == 2:
            up.focus()
        page.keyboard.press("Enter")
        page.locator(f".card-inbox:nth-child({place + 1})#{moved}").wait_for()
        page.wait_for_function("id => document.activeElement.closest('.card')?.id === id", arg=moved)

    assert page.input_value("#cards-text") == "typed but not sent"
    assert page.input_value(f"#{edited} textarea") == "edited but not saved"
    assert page.locator(f"#{edited} textarea").is_visible()

    page.click(f"#{edited} .card-save")  # saving closes the editor and keeps the other draft
    page.locator(f"#{edited} .card-body", has_text="edited but not saved").wait_for()
    assert not page.locator(f"#{edited} textarea").is_visible()
    page.wait_for_function("() => document.querySelector('#cards-text').value === 'typed but not sent'")


def test_evaluating_keeps_the_card_draft(server, page: Page):
    base, ids = server
    _open(page, f"{base}/projects/{ids['board']}", DESKTOPS[0])
    page.fill("#cards-text", "typed while it evaluates")
    page.click("#evaluation summary")
    page.fill("#idea-edit", "An idea")
    page.evaluate(
        "() => document.querySelector('#evaluation button').disabled = false"
    )  # no analyst in tests
    with page.expect_response(lambda r: "evaluation=1" in r.url):
        page.click("#evaluation button")
    page.locator("#evaluation .empty").wait_for()
    assert page.input_value("#cards-text") == "typed while it evaluates"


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
    assert page.locator("head script[src='/static/capture.js']").count() == 1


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
