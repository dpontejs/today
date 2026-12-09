"""Projects tab: a board of cards per project (feature 12) and an evaluation of portfolio ideas (feature 10).

The project row is written before the analyst is called, so a failed or slow evaluation never loses the idea;
the detail page then offers to evaluate again. Closing a project (portfolio entry, LinkedIn post) happens in
the `/fechar-projeto` Claude Code skill through MCP, not here."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from today.auth import require_session
from today.llm.analyst import AnalystError
from today.projects import cards, repo
from today.projects.evaluate import evaluate_idea

log = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(require_session)])

USER_STATUSES = ("active", "done", "dropped")


def _render(request: Request, status_code: int = 200, selected=None, **context) -> HTMLResponse:
    conn = request.app.state.conn
    return request.app.state.templates.TemplateResponse(
        request,
        "projects.html",
        {
            "projects": repo.list_projects(conn),
            "selected": selected,
            "list_url": "/projects",
            "cards": cards.list_cards(conn, selected.id) if selected else [],
            "stages": cards.STAGES,
            "max_card": cards.MAX_BODY,
            "analyst_on": request.app.state.analyst is not None,
            "error": None,
            "draft": {},
            "show_evaluation": False,
            "cards_error": None,
            "cards_draft": "",
            "card_error_id": None,
            "card_draft": "",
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


@router.get("/projects", response_class=HTMLResponse)
def projects_page(request: Request) -> HTMLResponse:
    return _render(request)


@router.post("/projects")
def create_project(
    request: Request, name: Annotated[str, Form()] = "", idea_md: Annotated[str, Form()] = ""
) -> Response:
    name, idea_md = name.strip(), _clean(idea_md)
    if not name or len(name) > repo.MAX_NAME or len(idea_md) > repo.MAX_IDEA:
        return _render(request, 422, error="project_invalid", draft={"name": name, "idea_md": idea_md})
    project_id = repo.create_project(request.app.state.conn, name, idea_md, request.app.state.clock())
    if idea_md:
        _evaluate(request, project_id)
    return RedirectResponse(f"/projects/{project_id}", status_code=303)


@router.get("/projects/{project_id}", response_class=HTMLResponse)
def project_detail(request: Request, project_id: int, evaluation: str = "") -> HTMLResponse:
    return _render(request, selected=_found(request, project_id), show_evaluation=evaluation == "1")


@router.post("/projects/{project_id}/evaluate")
def reevaluate(request: Request, project_id: int, idea_md: Annotated[str, Form()] = "") -> Response:
    project = _found(request, project_id)
    idea_md = _clean(idea_md)
    if len(idea_md) > repo.MAX_IDEA or not (idea_md or project.idea_md):
        return _render(
            request, 422, selected=project, error="project_idea_invalid", draft={"idea_md": idea_md}
        )
    if idea_md:
        repo.update_project(request.app.state.conn, project_id, request.app.state.clock(), idea_md=idea_md)
    _evaluate(request, project_id)
    return RedirectResponse(f"/projects/{project_id}?evaluation=1", status_code=303)


@router.post("/projects/{project_id}/status")
def set_status(request: Request, project_id: int, status: Annotated[str, Form()]) -> Response:
    _found(request, project_id)
    if status not in USER_STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {', '.join(USER_STATUSES)}")
    repo.update_project(request.app.state.conn, project_id, request.app.state.clock(), status=status)
    return RedirectResponse(f"/projects/{project_id}", status_code=303)


# --- board -----------------------------------------------------------------------------------------


def _card(request: Request, project_id: int, card_id: int) -> cards.Card:
    card = cards.get_card(request.app.state.conn, card_id)
    if card is None or card.project_id != project_id:
        raise HTTPException(status_code=404)
    return card


def _board(project_id: int) -> Response:
    return RedirectResponse(f"/projects/{project_id}", status_code=303)


@router.post("/projects/{project_id}/cards")
def add_cards(request: Request, project_id: int, text: Annotated[str, Form()] = "") -> Response:
    project = _found(request, project_id)
    try:
        bodies = cards.parse_lines(text)
    except ValueError:
        return _render(request, 422, selected=project, cards_error="cards_invalid", cards_draft=_clean(text))
    cards.add_cards(request.app.state.conn, project_id, bodies, request.app.state.clock())
    return _board(project_id)


@router.post("/projects/{project_id}/cards/{card_id}")
def edit_card(request: Request, project_id: int, card_id: int, body: Annotated[str, Form()] = "") -> Response:
    card = _card(request, project_id, card_id)
    body = _clean(body)
    try:
        cards.update_card(request.app.state.conn, card.id, request.app.state.clock(), body=body)
    except ValueError:
        project = _found(request, project_id)
        return _render(request, 422, selected=project, card_error_id=card.id, card_draft=body)
    return _board(project_id)


@router.post("/projects/{project_id}/cards/{card_id}/move")
def move_card(
    request: Request, project_id: int, card_id: int, stage: Annotated[str, Form()] = ""
) -> Response:
    card = _card(request, project_id, card_id)
    if stage not in cards.STAGES:
        raise HTTPException(status_code=422, detail=f"stage must be one of {', '.join(cards.STAGES)}")
    cards.update_card(request.app.state.conn, card.id, request.app.state.clock(), stage=stage)
    return _board(project_id)


@router.post("/projects/{project_id}/cards/{card_id}/up")
def card_up(request: Request, project_id: int, card_id: int) -> Response:
    cards.move_up(request.app.state.conn, _card(request, project_id, card_id).id)
    return _board(project_id)


@router.post("/projects/{project_id}/cards/{card_id}/delete")
def remove_card(request: Request, project_id: int, card_id: int) -> Response:
    cards.delete_card(request.app.state.conn, _card(request, project_id, card_id).id)
    return _board(project_id)
