import re

import pytest
from conftest import PASSPHRASE
from fastapi.testclient import TestClient

from today.app import create_app
from today.config import Settings

PT = {"Accept-Language": "pt-BR"}


@pytest.fixture
def client(settings: Settings) -> TestClient:
    c = TestClient(create_app(settings), base_url="https://testserver", follow_redirects=False)
    c.post("/login", data={"passphrase": PASSPHRASE})
    return c


def nav_html(html: str) -> str:
    match = re.search(r'<nav class="nav".*?</nav>', html, re.S)
    assert match, "no navigation on the page"
    return match.group(0)


PAGES = ("/", "/calendar", "/notes", "/projects/new", "/studies", "/jobs")


def tabs_html(html: str) -> str:
    """The phone's row of tabs of the current area, or ''."""
    match = re.search(r'<nav class="nav-tabs".*?</nav>', html, re.S)
    return match.group(0) if match else ""


def test_four_areas_on_every_page(client: TestClient):
    for path in PAGES:
        html = nav_html(client.get(path, headers=PT).text)
        areas = re.findall(r'<a class="nav-area[^"]*" href="([^"]+)"[^>]*>([^<]+)</a>', html)
        assert areas == [
            ("/", "ROTINA"),
            ("/projects", "PROJETOS"),
            ("/studies", "ESTUDOS"),
            ("/jobs", "VAGAS"),
        ]
        assert "MAIS" not in html


def test_routine_tabs_only_inside_routine(client: TestClient):
    for path in PAGES[:3]:
        tabs = tabs_html(client.get(path, headers=PT).text)
        assert re.findall(r'href="([^"]+)"', tabs) == ["/", "/calendar", "/notes"], path
        assert f'href="{path}" aria-current="page"' in tabs
        assert tabs.index("HOJE") < tabs.index("CALENDÁRIO") < tabs.index("ANOTAÇÕES")
    for path in PAGES[3:]:
        assert tabs_html(client.get(path).text) == "", path


def test_one_current_page_and_one_active_area(client: TestClient):
    areas = ("/", "/", "/", "/projects", "/studies", "/jobs")
    for path, area in zip(PAGES, areas, strict=True):
        html = nav_html(client.get(path).text)
        assert re.findall(r'href="([^"]+)" aria-current="page"', html) == [path.removesuffix("/new")]
        assert re.findall(r'<a class="nav-area is-active" href="([^"]+)"', html) == [area]


def test_login_has_no_nav(settings: Settings):
    anonymous = TestClient(create_app(settings), base_url="https://testserver")
    assert 'class="nav"' not in anonymous.get("/login").text


def render_split(client: TestClient, detail: str) -> str:
    source = (
        '{% extends "_split.html" %}{% block list %}LIST{% endblock %}{% block detail %}'
        + detail
        + "{% endblock %}"
    )
    template = client.app.state.templates.env.from_string(source)
    return template.render(t=lambda key: key.upper(), list_url="/things")


def test_split_template_renders_detail_flag(client: TestClient):
    with_detail = render_split(client, "DETAIL")
    assert "split-has-detail" in with_detail and 'href="/things"' in with_detail

    without = render_split(client, "  ")
    assert 'class="split"' in without and "split-has-detail" not in without and "LIST" in without


def test_today_stays_active_after_add_form_error(client: TestClient):
    """A failed add re-renders the Today page at /items; Today must still be the current section."""
    response = client.post("/items", data={"title": "", "due_at": ""})
    assert response.status_code == 422
    assert 'href="/" aria-current="page"' in response.text


def test_language_switch_reachable_from_every_section(client: TestClient):
    """Once in the sidebar (desktop) and once at the top of the page (phone)."""
    for path in PAGES:
        html = client.get(path, headers=PT).text
        assert 'href="/lang/en"' in nav_html(html), path
        assert html.count('href="/lang/en"') == 2, path
