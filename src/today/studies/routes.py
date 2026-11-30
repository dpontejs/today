"""Studies tab (feature 11): tracks (course, certification, book) with progress, domains and their items.

Items are assigned to tracks through MCP (`create_items`/`update_item` with `track_id`); this page creates
tracks and moves them between statuses. Tracks are never deleted: `dropped` puts them at the end."""

import re
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from today.auth import require_session
from today.studies import repo

router = APIRouter(dependencies=[Depends(require_session)])

MAX_NAME = 120
KEY_RE = re.compile(r"^[A-Z0-9_-]{1,16}$")


def _render(request: Request, status_code: int = 200, selected=None, **context) -> HTMLResponse:
    conn = request.app.state.conn
    today = request.app.state.clock().astimezone(request.app.state.settings.tz).date()
    tracks = repo.list_tracks(conn)
    detail = None
    if selected is not None:
        detail = {
            "domains": repo.list_domains(conn, selected.id),
            "items": repo.track_items(conn, selected.id),
        }
    return request.app.state.templates.TemplateResponse(
        request,
        "studies.html",
        {
            "tracks": tracks,
            "progress": {t.id: repo.progress(conn, t.id) for t in tracks},
            "days_left": {t.id: _days_left(t, today) for t in tracks},
            "selected": selected,
            "detail": detail,
            "kinds": repo.KINDS,
            "list_url": "/studies",
            "error": None,
            "draft": {},
            **context,
        },
        status_code=status_code,
    )


def _days_left(track: repo.Track, today: date) -> int | None:
    return (date.fromisoformat(track.target_date) - today).days if track.target_date else None


def _found(request: Request, track_id: int) -> repo.Track:
    track = repo.get_track(request.app.state.conn, track_id)
    if track is None:
        raise HTTPException(status_code=404)
    return track


@router.get("/studies", response_class=HTMLResponse)
def studies_page(request: Request) -> HTMLResponse:
    return _render(request)


@router.post("/studies")
def create_track(
    request: Request,
    name: Annotated[str, Form()] = "",
    kind: Annotated[str, Form()] = "",
    key: Annotated[str, Form()] = "",
    target_date: Annotated[str, Form()] = "",
) -> Response:
    conn = request.app.state.conn
    draft = {
        "name": name.strip(),
        "kind": kind,
        "key": key.strip().upper(),
        "target_date": target_date.strip(),
    }
    valid_name = 0 < len(draft["name"]) <= MAX_NAME
    error = None
    if not valid_name or kind not in repo.KINDS or not KEY_RE.match(draft["key"]):
        error = "study_invalid"
    elif repo.get_track_by_key(conn, draft["key"]) is not None:
        error = "study_key_taken"
    if error is None:
        try:
            track = repo.upsert_track(
                conn,
                request.app.state.clock(),
                key=draft["key"],
                name=draft["name"],
                kind=kind,
                target_date=draft["target_date"] or None,
            )
        except ValueError:
            error = "study_invalid"
    if error:
        return _render(request, 422, error=error, draft=draft)
    return RedirectResponse(f"/studies/{track.id}", status_code=303)


@router.get("/studies/{track_id}", response_class=HTMLResponse)
def study_detail(request: Request, track_id: int) -> HTMLResponse:
    return _render(request, selected=_found(request, track_id))


@router.post("/studies/{track_id}/status")
def set_status(request: Request, track_id: int, status: Annotated[str, Form()] = "") -> Response:
    _found(request, track_id)
    if status not in repo.STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {', '.join(repo.STATUSES)}")
    repo.set_status(request.app.state.conn, track_id, status, request.app.state.clock())
    return RedirectResponse(f"/studies/{track_id}", status_code=303)
