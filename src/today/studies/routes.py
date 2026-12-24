"""Studies tab. `/studies` is the roadmap (feature 13): the next step, the current stage and the notes.
`/studies/tracks` and `/studies/{id}` are the tracks (feature 11): course, certification or book, with
progress, domains and their items.

Items are assigned to tracks through MCP (`create_items`/`update_item` with `track_id`); this page creates
tracks, moves them between statuses and is the only one where study items show up and are completed.
Tracks are never deleted: `dropped` puts them at the end."""

from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from today.auth import require_session
from today.items.today import row_kind
from today.studies import notebook as nb
from today.studies import repo, roadmap

router = APIRouter(dependencies=[Depends(require_session)])

MAX_NAME = 120


def _render(
    request: Request, status_code: int = 200, selected=None, pending: bool = False, **context
) -> HTMLResponse:
    conn = request.app.state.conn
    now, tz = request.app.state.clock(), request.app.state.settings.tz
    today = now.astimezone(tz).date()
    tracks = repo.list_tracks(conn)
    detail = None
    if selected is not None:
        detail = {
            "domains": repo.list_domains(conn, selected.id),
            "rows": [(i, row_kind(i, now, tz)) for i in repo.track_items(conn, selected.id)],
        }
        if selected.kind == "certification":
            detail |= {
                "attempts": nb.list_attempts(conn, selected.id),
                "errors": nb.list_errors(conn, selected.id, reviewed=False if pending else None),
                "counts": nb.error_counts(conn, selected.id),
                "domain_names": {d.code: d.name for d in detail["domains"]},
                "pending": pending,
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
            "list_url": "/studies/tracks",
            "error": None,
            "draft": {},
            "attempt_error": None,
            "attempt_draft": {},
            "error_error": None,
            "error_draft": {},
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


def _roadmap(request: Request, status_code: int = 200, **context) -> HTMLResponse:
    conn = request.app.state.conn
    now, tz = request.app.state.clock(), request.app.state.settings.tz
    steps = roadmap.list_steps(conn)
    current = roadmap.next_step(conn)
    by_stage = [(g, [s for s in steps if s.stage_key == g.key]) for g in roadmap.list_stages(conn)]
    today = now.astimezone(tz).date()
    return request.app.state.templates.TemplateResponse(
        request,
        "roadmap.html",
        {
            "now": current,
            "stages": [(g, rows) for g, rows in by_stage if rows],
            "done_today": [
                s
                for s in steps
                if s.done_at and datetime.fromisoformat(s.done_at).astimezone(tz).date() == today
            ],
            "max_note": roadmap.MAX_NOTE,
            "error": None,
            "error_key": None,
            "draft": "",
            **context,
        },
        status_code=status_code,
    )


@router.get("/studies", response_class=HTMLResponse)
def roadmap_page(request: Request) -> HTMLResponse:
    return _roadmap(request)


@router.post("/studies/steps/{key}/done")
def complete_step(
    request: Request,
    key: str,
    note: Annotated[str, Form()] = "",
    skip_note: Annotated[str, Form()] = "",
) -> Response:
    conn = request.app.state.conn
    current = roadmap.next_step(conn)
    if roadmap.get_step(conn, key) is None:
        raise HTTPException(status_code=404)
    try:
        roadmap.complete(conn, request.app.state.clock(), key, note=note, skip_note=skip_note == "1")
    except ValueError:
        error = "step_note_long" if note.strip() else "step_note_required"
        return _roadmap(request, 422, error=error, error_key=key, draft=note)
    # Finishing the next step goes on to the following one; any other step goes back to its row.
    is_next = current is not None and current.key == key
    return RedirectResponse("/studies" if is_next else f"/studies#step-{key}", status_code=303)


@router.post("/studies/steps/{key}/reopen")
def reopen_step(request: Request, key: str) -> Response:
    if roadmap.reopen(request.app.state.conn, request.app.state.clock(), key) is None:
        raise HTTPException(status_code=404)
    return RedirectResponse("/studies", status_code=303)


@router.get("/studies/tracks", response_class=HTMLResponse)
def tracks_page(request: Request) -> HTMLResponse:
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
    if not valid_name or kind not in repo.KINDS or not repo.KEY_RE.match(draft["key"]):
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


# `:int`: otherwise the language switch on a refused step form takes "/studies/steps" for a track.
@router.get("/studies/{track_id:int}", response_class=HTMLResponse)
def study_detail(request: Request, track_id: int, pending: str = "") -> HTMLResponse:
    return _render(request, selected=_found(request, track_id), pending=pending == "1")


@router.post("/studies/{track_id}/status")
def set_status(request: Request, track_id: int, status: Annotated[str, Form()] = "") -> Response:
    _found(request, track_id)
    if status not in repo.STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {', '.join(repo.STATUSES)}")
    repo.set_status(request.app.state.conn, track_id, status, request.app.state.clock())
    return RedirectResponse(f"/studies/{track_id}", status_code=303)


def _pair(raw: str) -> list[int] | None:
    """'3/5' -> [3, 5]; blank -> None; anything else raises ValueError."""
    raw = raw.strip()
    if not raw:
        return None
    correct, _, total = raw.partition("/")
    return [int(correct), int(total)]


@router.post("/studies/{track_id}/attempts")
async def add_attempt(request: Request, track_id: int) -> Response:
    track = _found(request, track_id)
    form = await request.form()
    draft = {k: str(v) for k, v in form.items()}
    try:
        by_domain = {}
        for code in [d.code for d in repo.list_domains(request.app.state.conn, track_id)]:
            pair = _pair(draft.get(f"d_{code}", ""))
            if pair is not None:
                by_domain[code] = pair
        nb.add_attempt(
            request.app.state.conn,
            request.app.state.clock(),
            track_id=track_id,
            source=draft.get("source", ""),
            taken_at=draft.get("taken_at", ""),
            correct=int(draft.get("correct", "")),
            total=int(draft.get("total", "")),
            by_domain=by_domain,
        )
    except ValueError:
        return _render(
            request, 422, selected=track, attempt_error="study_attempt_invalid", attempt_draft=draft
        )
    return RedirectResponse(f"/studies/{track_id}", status_code=303)


@router.post("/studies/{track_id}/errors")
def add_error(
    request: Request,
    track_id: int,
    origin: Annotated[str, Form()] = "",
    task: Annotated[str, Form()] = "",
    rule: Annotated[str, Form()] = "",
) -> Response:
    track = _found(request, track_id)
    try:
        nb.add_error(
            request.app.state.conn,
            request.app.state.clock(),
            track_id=track_id,
            origin=origin,
            task=task,
            rule=rule,
        )
    except ValueError:
        draft = {"origin": origin, "task": task, "rule": rule}
        return _render(request, 422, selected=track, error_error="study_error_invalid", error_draft=draft)
    return RedirectResponse(f"/studies/{track_id}", status_code=303)


@router.post("/studies/{track_id}/errors/{error_id}/reviewed")
def toggle_reviewed(
    request: Request, track_id: int, error_id: int, pending: Annotated[str, Form()] = ""
) -> Response:
    _found(request, track_id)
    error = nb.get_error(request.app.state.conn, error_id)
    if error is None or error.track_id != track_id:
        raise HTTPException(status_code=404)
    nb.set_reviewed(request.app.state.conn, error_id, error.reviewed_at is None, request.app.state.clock())
    suffix = "?pending=1" if pending == "1" else ""
    return RedirectResponse(
        f"/studies/{track_id}{suffix}#e-{error_id}" if not suffix else f"/studies/{track_id}{suffix}",
        status_code=303,
    )
