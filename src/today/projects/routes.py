"""Projects tab: a board of cards per project (feature 12) and an evaluation of portfolio ideas (feature 10).

The project row is written before the analyst is called, so a failed or slow evaluation never loses the idea;
the detail page then offers to evaluate again. Closing a project (portfolio entry, LinkedIn post) happens in
the `/fechar-projeto` Claude Code skill through MCP, not here."""

import logging
from dataclasses import dataclass, replace
from datetime import date, datetime
from typing import Annotated
from urllib.parse import urlencode
from zlib import crc32

from fastapi import APIRouter, Depends, Form, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from today.auth import require_session
from today.llm.analyst import AnalystError
from today.projects import cards, repo
from today.projects.evaluate import evaluate_idea

log = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(require_session)])

TAG_COLORS = 8  # .tag-0 to .tag-7 in app.css; a tag always gets the same one
OPEN_STATUSES = ("idea", "active")
USER_STATUSES = ("active", "done", "dropped")


def _render(
    request: Request, template: str, status_code: int = 200, selected=None, **context
) -> HTMLResponse:
    """Every page of the area has the tabs: the open projects, plus the selected one even if closed."""
    projects = sorted(repo.list_projects(request.app.state.conn), key=lambda p: p.id)
    is_open = {p.id: p.status in OPEN_STATUSES for p in projects}
    return request.app.state.templates.TemplateResponse(
        request,
        template,
        {
            "tabs": [p for p in projects if is_open[p.id] or (selected and p.id == selected.id)],
            "closed": [p for p in projects if not is_open[p.id]],
            "selected": selected,
            "analyst_on": request.app.state.analyst is not None,
            "error": None,
            "draft": {},
            **context,
        },
        status_code=status_code,
    )


def _found(request: Request, project_id: int) -> repo.Project:
    project = repo.get_project(request.app.state.conn, project_id)
    if project is None:
        raise HTTPException(status_code=404)
    return project


def _clean(text: str) -> str:
    """Browsers send textarea line breaks as CRLF, which `maxlength` counts as one character."""
    return text.replace("\r\n", "\n").replace("\r", "\n").strip()


def _evaluate(request: Request, project_id: int) -> None:
    """Best effort: on any analyst failure the project stays, with the previous evaluation (or none)."""
    state = request.app.state
    if state.analyst is None:
        return
    try:
        evaluate_idea(state.conn, state.analyst, state.settings.projects_model, project_id, state.clock())
    except AnalystError as exc:
        log.warning("project %s evaluation failed: %s", project_id, exc)
    except ValueError:
        if repo.get_project(state.conn, project_id) is not None:
            raise
        log.info("project %s was deleted during its evaluation", project_id)


@router.get("/projects")
def projects_page(request: Request) -> Response:
    """The first open project's board; with none, the form for a new one."""
    ids = [p.id for p in repo.list_projects(request.app.state.conn) if p.status in OPEN_STATUSES]
    return RedirectResponse(f"/projects/{min(ids)}" if ids else "/projects/new", status_code=303)


@router.get("/projects/new", response_class=HTMLResponse)
def new_project(request: Request) -> HTMLResponse:
    return _render(request, "project_new.html")


@router.post("/projects")
def create_project(
    request: Request, name: Annotated[str, Form()] = "", idea_md: Annotated[str, Form()] = ""
) -> Response:
    name, idea_md = name.strip(), _clean(idea_md)
    if not name or len(name) > repo.MAX_NAME or len(idea_md) > repo.MAX_IDEA:
        draft = {"name": name, "idea_md": idea_md}
        return _render(request, "project_new.html", 422, error="project_invalid", draft=draft)
    project_id = repo.create_project(request.app.state.conn, name, idea_md, request.app.state.clock())
    if not idea_md:
        return RedirectResponse(f"/projects/{project_id}", status_code=303)
    _evaluate(request, project_id)
    return RedirectResponse(f"/projects/{project_id}/about", status_code=303)


def _render_about(request: Request, project: repo.Project, status_code: int = 200, **context) -> HTMLResponse:
    n_cards = len(cards.list_cards(request.app.state.conn, project.id))
    return _render(request, "project_about.html", status_code, selected=project, n_cards=n_cards, **context)


@router.get("/projects/{project_id}/about", response_class=HTMLResponse)
def about_project(request: Request, project_id: int) -> Response:
    project = repo.get_project(request.app.state.conn, project_id)
    return _render_about(request, project) if project else RedirectResponse("/projects", status_code=303)


@router.post("/projects/{project_id}/evaluate")
def reevaluate(request: Request, project_id: int, idea_md: Annotated[str, Form()] = "") -> Response:
    project = _found(request, project_id)
    idea_md = _clean(idea_md)
    if len(idea_md) > repo.MAX_IDEA or not (idea_md or project.idea_md):
        return _render_about(request, project, 422, error="project_idea_invalid", draft={"idea_md": idea_md})
    if idea_md:
        repo.update_project(request.app.state.conn, project_id, request.app.state.clock(), idea_md=idea_md)
    _evaluate(request, project_id)
    return RedirectResponse(f"/projects/{project_id}/about", status_code=303)


@router.post("/projects/{project_id}/status")
def set_status(request: Request, project_id: int, status: Annotated[str, Form()]) -> Response:
    _found(request, project_id)
    if status not in USER_STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {', '.join(USER_STATUSES)}")
    repo.update_project(request.app.state.conn, project_id, request.app.state.clock(), status=status)
    return RedirectResponse(f"/projects/{project_id}/about", status_code=303)


@router.post("/projects/{project_id}/delete")
def delete_project(request: Request, project_id: int) -> Response:
    repo.delete_project(request.app.state.conn, _found(request, project_id).id)
    return RedirectResponse("/projects", status_code=303)


# --- board -----------------------------------------------------------------------------------------
# The filter lives in the query (`tag`, `from`, `to`): every answer goes back to the board filtered as it was.


@dataclass(frozen=True)
class BoardFilter:
    """Cards with the tag that entered their current column between two days, both included."""

    tag: str = ""
    start: date | None = None
    end: date | None = None

    @property
    def query(self) -> str:
        fields = {"tag": self.tag, "from": self.start, "to": self.end}
        given = {k: v for k, v in fields.items() if v}
        return f"?{urlencode(given)}" if given else ""

    def has_day(self, day: date) -> bool:
        start, end = self.start, self.end or self.start  # only `from`: that one day
        if start and end and start > end:
            start, end = end, start
        return (start is None or day >= start) and (end is None or day <= end)


def _day(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _filter(tag: str = "", start: Annotated[str, Query(alias="from")] = "", to: str = "") -> BoardFilter:
    return BoardFilter(tag, _day(start), _day(to))


Filter = Annotated[BoardFilter, Depends(_filter)]


def _card(request: Request, project_id: int, card_id: int) -> cards.Card:
    card = cards.get_card(request.app.state.conn, card_id)
    if card is None or card.project_id != project_id:
        raise HTTPException(status_code=404)
    return card


def _board(project_id: int, shown: BoardFilter) -> Response:
    return RedirectResponse(f"/projects/{project_id}{shown.query}", status_code=303)


def _render_board(
    request: Request, project: repo.Project, shown: BoardFilter, status_code: int = 200, **context
) -> HTMLResponse:
    conn, tz = request.app.state.conn, request.app.state.settings.tz
    tags = cards.list_tags(conn, project.id)
    if shown.tag not in tags:  # the last card with the tag may be gone
        shown = replace(shown, tag="")

    def since(card: cards.Card) -> datetime:
        return datetime.fromisoformat(card.stage_at).astimezone(tz)

    board = [
        c
        for c in cards.list_cards(conn, project.id)
        if shown.tag in ("", *c.tags) and shown.has_day(since(c).date())
    ]
    return _render(
        request,
        "project_board.html",
        status_code,
        selected=project,
        columns=[(stage, [c for c in board if c.stage == stage]) for stage in cards.STAGES],
        tags=tags,
        shown=shown,
        query=shown.query,
        query_with=lambda **changes: replace(shown, **changes).query,
        since=since,
        tag_color=lambda t: crc32(t.encode()) % TAG_COLORS,
        **{"card": None, "card_draft": None, "add_error": None, "add_draft": {}, **context},
    )


@router.get("/projects/{project_id}", response_class=HTMLResponse)
def project_board(request: Request, project_id: int, shown: Filter) -> Response:
    """A deleted project (Back, reload, old link) goes to the others: the installed app has no address bar."""
    project = repo.get_project(request.app.state.conn, project_id)
    return (
        _render_board(request, project, shown) if project else RedirectResponse("/projects", status_code=303)
    )


@router.post("/projects/{project_id}/cards")
def add_cards(
    request: Request,
    project_id: int,
    shown: Filter,
    text: Annotated[str, Form()] = "",
    tags: Annotated[str, Form()] = "",
    stage: Annotated[str, Form()] = "backlog",
) -> Response:
    project = _found(request, project_id)
    _check_stage(stage)
    try:
        new = [cards.NewCard(title, tags=tags.split(",")) for title in cards.parse_lines(text)]
        cards.add_cards(request.app.state.conn, project_id, new, request.app.state.clock(), stage)
    except ValueError:
        draft = {"text": _clean(text), "tags": tags}
        return _render_board(request, project, shown, 422, add_error=stage, add_draft=draft)
    today = request.app.state.clock().astimezone(request.app.state.settings.tz).date()
    if not shown.has_day(today):  # the new cards would not show up, as if they had not been saved
        shown = replace(shown, start=None, end=None)
    return _board(project_id, shown)


def _check_stage(stage: str) -> None:
    if stage not in cards.STAGES:
        raise HTTPException(status_code=422, detail=f"stage must be one of {', '.join(cards.STAGES)}")


@router.get("/projects/{project_id}/cards/{card_id}", response_class=HTMLResponse)
def show_card(request: Request, project_id: int, card_id: int, shown: Filter) -> HTMLResponse:
    return _render_board(
        request, _found(request, project_id), shown, card=_card(request, project_id, card_id)
    )


@router.post("/projects/{project_id}/cards/{card_id}")
def edit_card(
    request: Request,
    project_id: int,
    card_id: int,
    shown: Filter,
    title: Annotated[str, Form()] = "",
    description: Annotated[str, Form()] = "",
    tags: Annotated[str, Form()] = "",
    was_title: Annotated[str | None, Form()] = None,
    was_description: Annotated[str, Form()] = "",
    was_tags: Annotated[str, Form()] = "",
    stage: Annotated[str | None, Form()] = None,
) -> Response:
    """Save the card; with `stage` (the column buttons) it also goes to the top of that column.

    `was_*` is the card as it was opened: a field equal to it was not edited and is not written, because
    Claude may have changed it through MCP while the card was open."""
    card = _card(request, project_id, card_id)
    if stage is not None:
        _check_stage(stage)
    opened = was_title is not None
    title, description, was_description = title.strip(), _clean(description), _clean(was_description)
    try:
        cards.update_card(
            request.app.state.conn,
            card.id,
            request.app.state.clock(),
            title=None if opened and title == was_title else title,
            description=None if opened and description == was_description else description,
            tags=None if opened and tags == was_tags else tags.split(","),
            stage=stage,
            position=None if stage is None else 1,
        )
    except ValueError:
        draft = {"title": title, "description": description, "tags": tags}
        if opened:
            draft |= {"was_title": was_title, "was_description": was_description, "was_tags": was_tags}
        return _render_board(request, _found(request, project_id), shown, 422, card=card, card_draft=draft)
    return _board(project_id, shown)


@router.post("/projects/{project_id}/cards/{card_id}/move")
def move_card(
    request: Request,
    project_id: int,
    card_id: int,
    shown: Filter,
    stage: Annotated[str, Form()] = "",
    after: Annotated[int, Form()] = 0,
) -> Response:
    """Drag and drop: right below the card `after`, or at the top with 0."""
    card = _card(request, project_id, card_id)
    _check_stage(stage)
    cards.update_card(request.app.state.conn, card.id, request.app.state.clock(), stage=stage, after=after)
    return _board(project_id, shown)


@router.post("/projects/{project_id}/cards/{card_id}/delete")
def remove_card(request: Request, project_id: int, card_id: int, shown: Filter) -> Response:
    cards.delete_card(request.app.state.conn, _card(request, project_id, card_id).id)
    return _board(project_id, shown)
