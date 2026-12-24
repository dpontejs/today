"""MCP server: items (list, create, edit, complete, reopen, delete), collected jobs and the profile they are
analyzed against, projects with their boards, study tracks and notes (ADR 0005, features 07, 08, 10 to 13).

The tool logic lives in plain functions over a connection (easy to test); `build_mcp` wraps them as MCP tools
and `mount_mcp` serves them at `/mcp` behind a bearer token. Stateless HTTP with JSON responses: every call
stands alone, which fits one process (ADR 0001) and short tools.
"""

import hmac
import sqlite3
from dataclasses import asdict
from datetime import date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import FastAPI
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from today import notes as notes_repo
from today.items.reminders import add_reminders, clean_reminders, list_reminders, replace_unsent_reminders
from today.items.repo import Item, ItemIn, insert_item, mark_done, reopen
from today.items.repo import delete_item as delete_row
from today.items.repo import update_item as update_row
from today.items.today import build_today
from today.jobs import analysis_repo
from today.jobs import repo as jobs_repo
from today.jobs.models import JobAnalysis
from today.projects import cards as cards_repo
from today.projects import repo as projects_repo
from today.projects.gaps import GapStat, gap_stats
from today.studies import notebook, roadmap
from today.studies import repo as studies_repo

MAX_DESCRIPTION = 2000
MAX_JOBS = 100
MAX_PROFILE = 20_000

MAX_BATCH = 100
SOURCE = "mcp"


class DraftIn(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    due_at: datetime = Field(description="ISO 8601. Without an offset it is America/Fortaleza local time.")
    notes: str | None = Field(default=None, max_length=2000)
    source_key: str | None = Field(
        default=None,
        max_length=200,
        description="Stable id for imports, e.g. 'roadmap:M0:book-ch-1-2'. An existing key is skipped.",
    )
    reminders: list[datetime] | None = Field(
        default=None,
        description="When to notify (ISO 8601, local if no offset). Omitted: once at due_at. []: never. "
        "Ignored with track_id: study items never notify.",
    )
    track_id: int | None = Field(default=None, description="Study track that owns the item (see list_tracks)")


class ItemOut(BaseModel):
    id: int
    title: str
    notes: str | None
    due_at: str = Field(description="ISO 8601 in America/Fortaleza")
    status: Literal["open", "done"]
    source: str
    source_key: str | None
    reminders: list[str] = Field(description="Notification times, ISO 8601 in America/Fortaleza")
    track_id: int | None = None


class JobOut(BaseModel):
    id: int
    source: str
    company: str
    title: str
    location: str | None
    workplace: Literal["remote", "hybrid", "onsite"] | None
    url: str
    description: str | None = Field(description=f"Plain text, cut at {MAX_DESCRIPTION} characters")
    published_at: str | None = Field(description="ISO 8601 in America/Fortaleza")
    first_seen_at: str = Field(description="ISO 8601 in America/Fortaleza")
    status: Literal["new", "analyzed", "dismissed", "interested", "applied"]
    score: int | None = Field(default=None, description="0-100 fit against the profile; None if not analyzed")
    analysis: JobAnalysis | None = None
    closed_at: str | None = Field(
        default=None, description="When the job was found closed (ISO 8601); None: open"
    )


class DomainIn(BaseModel):
    code: str = Field(min_length=1, max_length=8, description="e.g. '1'; errors and scores refer to it")
    name: str = Field(min_length=1, max_length=200)
    weight: float | None = Field(default=None, description="Share of the exam in percent, e.g. 28")


class TrackOut(BaseModel):
    id: int
    key: str
    name: str
    kind: Literal["course", "certification", "book"]
    status: Literal["active", "paused", "done", "dropped"]
    target_date: str | None = Field(description="YYYY-MM-DD, e.g. the exam day")
    url: str | None


class AttemptOut(BaseModel):
    id: int
    track_id: int
    source: str
    taken_at: str = Field(description="YYYY-MM-DD")
    correct: int
    total: int
    scaled: int | None
    by_domain: dict[str, list[int]] = Field(description="domain code -> [correct, total]")
    notes: str | None


class ErrorOut(BaseModel):
    id: int
    track_id: int
    attempt_id: int | None
    origin: str
    task: str
    domain: str
    skill: str | None
    scenario: str | None
    keywords: str | None
    chosen: str | None
    chosen_why: str | None
    correct_answer: str | None
    others_why: str | None
    error_type: Literal["knowledge", "reading", "trap"] | None
    rule: str
    reviewed: bool


class ErrorCounts(BaseModel):
    by_domain: dict[str, int]
    by_type: dict[str, int] = Field(description="knowledge, reading, trap or unset -> count")
    pending: int = Field(description="Errors not reviewed yet")


class TrackDetail(TrackOut):
    domains: list[DomainIn]
    done: int
    total: int
    open_items: list[ItemOut]
    latest_attempt: AttemptOut | None = None
    errors: ErrorCounts


class StepDraft(BaseModel):
    key: str = Field(description="Stable id, unique in the whole roadmap, e.g. 'fas-8'")
    lane: Literal["eng", "ml"]
    kind: Literal["reading", "course", "review", "deliverable"]
    title: str = Field(min_length=1, max_length=roadmap.MAX_TITLE)
    detail: str = Field(
        default="",
        max_length=roadmap.MAX_DETAIL,
        description="Where to find it, or when a deliverable counts as done",
    )


class StageOut(BaseModel):
    key: str
    title: str
    position: int
    done: int
    total: int


class StepOut(BaseModel):
    key: str
    stage_key: str
    lane: str
    kind: str
    title: str
    detail: str
    note_md: str
    done_at: str | None


class RoadmapOut(BaseModel):
    stages: list[StageOut]
    next_step: StepOut | None
    steps: list[StepOut]


class NoteFileOut(BaseModel):
    path: str
    content: str


class Profile(BaseModel):
    body_md: str
    updated: bool = Field(description="False while the profile was never set")


class Deleted(BaseModel):
    deleted: int


class ItemsByBucket(BaseModel):
    late: list[ItemOut]
    today: list[ItemOut]
    next: list[ItemOut]
    done_today: list[ItemOut]


class CreateResult(BaseModel):
    created: list[ItemOut]
    skipped_source_keys: list[str]


def _local(value: datetime, tz: ZoneInfo) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=tz)


def _parse(value: str, tz: ZoneInfo, field: str) -> datetime:
    try:
        return _local(datetime.fromisoformat(value), tz)
    except ValueError:
        raise ValueError(f"{field} must be ISO 8601, e.g. 2026-11-20T09:00") from None


def _out(conn: sqlite3.Connection, item: Item, tz: ZoneInfo) -> dict:
    return {
        "id": item.id,
        "title": item.title,
        "notes": item.notes,
        "due_at": item.due_at.astimezone(tz).isoformat(),
        "status": item.status,
        "source": item.source,
        "source_key": item.source_key,
        "reminders": [r.astimezone(tz).isoformat() for r in list_reminders(conn, item.id)],
        "track_id": item.track_id,
    }


def _check_track(conn: sqlite3.Connection, track_id: int | None) -> None:
    if track_id is not None and studies_repo.get_track(conn, track_id) is None:
        raise ValueError(f"track {track_id} not found")


# --- tool logic ------------------------------------------------------------------------------------


def list_items(conn: sqlite3.Connection, now: datetime, tz: ZoneInfo, days: int = 7) -> dict:
    if not 1 <= days <= 60:
        raise ValueError("days must be between 1 and 60")
    view = build_today(conn, now, tz, next_days=days)
    return {
        "late": [_out(conn, i, tz) for i in view.late],
        "today": [_out(conn, i, tz) for i in view.today],
        "next": [_out(conn, i, tz) for i in view.next],
        "done_today": [_out(conn, i, tz) for i in view.done_today],
    }


def create_items(conn: sqlite3.Connection, drafts: list[DraftIn], now: datetime, tz: ZoneInfo) -> dict:
    if len(drafts) > MAX_BATCH:
        raise ValueError(f"send at most {MAX_BATCH} items per call")
    for d in drafts:
        _check_track(conn, d.track_id)
    created, skipped = [], []
    for d in drafts:
        due = _local(d.due_at, tz)
        data = ItemIn(title=d.title.strip(), due_at=due, notes=d.notes)
        item = insert_item(conn, data, now, source=SOURCE, source_key=d.source_key, track_id=d.track_id)
        if item is None:
            skipped.append(d.source_key)
            continue
        if d.track_id is None:  # study items never notify
            wanted = [due] if d.reminders is None else [_local(r, tz) for r in d.reminders]
            add_reminders(conn, item.id, clean_reminders(wanted, due_at=due, now=now))
        created.append(_out(conn, item, tz))
    return {"created": created, "skipped_source_keys": skipped}


def complete_item(conn: sqlite3.Connection, item_id: int, now: datetime, tz: ZoneInfo) -> dict:
    item = mark_done(conn, item_id, now)
    if item is None:
        raise ValueError(f"item {item_id} not found")
    return _out(conn, item, tz)


def reopen_item(conn: sqlite3.Connection, item_id: int, tz: ZoneInfo) -> dict:
    item = reopen(conn, item_id)
    if item is None:
        raise ValueError(f"item {item_id} not found")
    return _out(conn, item, tz)


def update_item(
    conn: sqlite3.Connection,
    item_id: int,
    now: datetime,
    tz: ZoneInfo,
    title: str | None = None,
    due_at: str | None = None,
    notes: str | None = None,
    reminders: list[str] | None = None,
    track_id: int | None = None,
) -> dict:
    """Change only what is given. `notes=""` clears the notes; `reminders` replaces the unsent ones;
    `track_id=0` takes the item out of its track."""
    if title is None and due_at is None and notes is None and reminders is None and track_id is None:
        raise ValueError("nothing to update: pass title, due_at, notes, reminders or track_id")
    changes: dict = {}
    if track_id is not None:
        _check_track(conn, track_id or None)
        changes["track_id"] = track_id or None
    if title is not None:
        if not title.strip() or len(title.strip()) > 200:
            raise ValueError("title must have 1 to 200 characters")
        changes["title"] = title.strip()
    if due_at is not None:
        changes["due_at"] = _parse(due_at, tz, "due_at")
    if notes is not None:
        changes["notes"] = notes.strip()[:2000] or None
    times = [_parse(r, tz, "reminders") for r in reminders] if reminders is not None else None

    item = update_row(conn, item_id, changes)
    if item is None:
        raise ValueError(f"item {item_id} not found")
    if times is not None:
        replace_unsent_reminders(conn, item_id, clean_reminders(times, due_at=item.due_at, now=now))
    return _out(conn, item, tz)


def delete_item(conn: sqlite3.Connection, item_id: int) -> dict:
    if not delete_row(conn, item_id):
        raise ValueError(f"item {item_id} not found")
    return {"deleted": item_id}


def _track_out(track: studies_repo.Track) -> dict:
    return {f: getattr(track, f) for f in ("id", "key", "name", "kind", "status", "target_date", "url")}


def upsert_track(
    conn: sqlite3.Connection,
    now: datetime,
    tz: ZoneInfo,
    key: str,
    name: str,
    kind: str,
    target_date: str | None = None,
    url: str | None = None,
    status: str | None = None,
    domains: list[DomainIn] | None = None,
) -> dict:
    if not key.strip() or not name.strip():
        raise ValueError("key and name are required")
    track = studies_repo.upsert_track(
        conn,
        now,
        key=key.strip().upper(),
        name=name.strip(),
        kind=kind,
        target_date=target_date,
        url=url,
        status=status,
        domains=None if domains is None else [studies_repo.Domain(d.code, d.name, d.weight) for d in domains],
    )
    return _track_out(track)


def list_tracks(conn: sqlite3.Connection, status: str = "active") -> list[dict]:
    if status != "all" and status not in studies_repo.STATUSES:
        raise ValueError(f"status must be all or one of {', '.join(studies_repo.STATUSES)}")
    return [_track_out(t) for t in studies_repo.list_tracks(conn, None if status == "all" else status)]


def get_track(conn: sqlite3.Connection, track_id: int, tz: ZoneInfo) -> dict:
    track = studies_repo.get_track(conn, track_id)
    if track is None:
        raise ValueError(f"track {track_id} not found")
    done, total = studies_repo.progress(conn, track_id) or (0, 0)
    attempts = notebook.list_attempts(conn, track_id)
    return {
        **_track_out(track),
        "domains": [asdict(d) for d in studies_repo.list_domains(conn, track_id)],
        "done": done,
        "total": total,
        "open_items": [
            _out(conn, i, tz) for i in studies_repo.track_items(conn, track_id) if i.status == "open"
        ],
        "latest_attempt": _attempt_out(attempts[-1]) if attempts else None,
        "errors": notebook.error_counts(conn, track_id),
    }


def _step_out(step: roadmap.Step, tz: ZoneInfo) -> dict:
    done_at = datetime.fromisoformat(step.done_at).astimezone(tz).isoformat() if step.done_at else None
    return {**{f: getattr(step, f) for f in StepOut.model_fields}, "done_at": done_at}


def _check_roadmap_stage(conn: sqlite3.Connection, stage: str | None) -> None:
    if stage is not None and stage not in {g.key for g in roadmap.list_stages(conn)}:
        raise ValueError(f"stage {stage} not found")


def get_roadmap(conn: sqlite3.Connection, tz: ZoneInfo, stage: str | None = None) -> dict:
    _check_roadmap_stage(conn, stage)
    current = roadmap.next_step(conn)
    shown = stage or (current.stage_key if current else None)
    return {
        "stages": [asdict(g) for g in roadmap.list_stages(conn)],
        "next_step": _step_out(current, tz) if current else None,
        "steps": [_step_out(s, tz) for s in roadmap.list_steps(conn, shown)] if shown else [],
    }


def save_stage(
    conn: sqlite3.Connection,
    now: datetime,
    tz: ZoneInfo,
    key: str,
    title: str,
    position: int,
    steps: list[StepDraft],
) -> dict:
    roadmap.save_stage(conn, now, key, title, position, [roadmap.StepIn(**s.model_dump()) for s in steps])
    return get_roadmap(conn, tz, key)


def complete_step(
    conn: sqlite3.Connection, now: datetime, tz: ZoneInfo, key: str, note: str, skip_note: bool
) -> dict:
    step = roadmap.complete(conn, now, key, note=note, skip_note=skip_note)
    if step is None:
        raise ValueError(f"step {key} not found")
    return _step_out(step, tz)


def reopen_step(conn: sqlite3.Connection, now: datetime, tz: ZoneInfo, key: str) -> dict:
    step = roadmap.reopen(conn, now, key)
    if step is None:
        raise ValueError(f"step {key} not found")
    return _step_out(step, tz)


def export_notes(conn: sqlite3.Connection, stage: str | None = None) -> list[dict]:
    _check_roadmap_stage(conn, stage)
    return [asdict(f) for f in roadmap.export_notes(conn, stage)]


def _attempt_out(attempt: notebook.Attempt) -> dict:
    data = asdict(attempt)
    data.pop("created_at")
    return data


def _error_out(error: notebook.StudyError) -> dict:
    data = asdict(error)
    data.pop("created_at")
    data["reviewed"] = data.pop("reviewed_at") is not None
    return data


def add_attempt(conn: sqlite3.Connection, now: datetime, track_id: int, **fields) -> dict:
    return _attempt_out(notebook.add_attempt(conn, now, track_id=track_id, **fields))


def add_error(conn: sqlite3.Connection, now: datetime, track_id: int, **fields) -> dict:
    optional = {k: v for k, v in fields.items() if v is not None}
    return _error_out(notebook.add_error(conn, now, track_id=track_id, **optional))


def update_error(conn: sqlite3.Connection, error_id: int, **changes) -> dict:
    changes = {k: v for k, v in changes.items() if v is not None}
    if not changes:
        raise ValueError("nothing to update")
    error = notebook.update_error(conn, error_id, **changes)
    if error is None:
        raise ValueError(f"error {error_id} not found")
    return _error_out(error)


def set_error_reviewed(conn: sqlite3.Connection, error_id: int, reviewed: bool, now: datetime) -> dict:
    error = notebook.set_reviewed(conn, error_id, reviewed, now)
    if error is None:
        raise ValueError(f"error {error_id} not found")
    return _error_out(error)


def _job_out(job: jobs_repo.JobRow, tz: ZoneInfo, analysis: JobAnalysis | None = None) -> dict:
    description = job.description
    if description and len(description) > MAX_DESCRIPTION:
        description = description[:MAX_DESCRIPTION] + "…"
    return {
        "id": job.id,
        "source": job.source,
        "company": job.company,
        "title": job.title,
        "location": job.location,
        "workplace": job.workplace,
        "url": job.url,
        "description": description,
        "published_at": job.published_at.astimezone(tz).isoformat() if job.published_at else None,
        "first_seen_at": job.first_seen_at.astimezone(tz).isoformat(),
        "status": job.status,
        "score": analysis.score if analysis else None,
        "analysis": analysis.model_dump() if analysis else None,
        "closed_at": job.closed_at.astimezone(tz).isoformat() if job.closed_at else None,
    }


def list_jobs(
    conn: sqlite3.Connection,
    tz: ZoneInfo,
    status: str | None = None,
    limit: int = 30,
    min_score: int | None = None,
) -> list[dict]:
    """status None: `new`, or every status when min_score is given (scored jobs are already `analyzed`)."""
    if not 1 <= limit <= MAX_JOBS:
        raise ValueError(f"limit must be between 1 and {MAX_JOBS}")
    if status is None:
        status = "all" if min_score is not None else "new"
    rows = analysis_repo.jobs_with_analysis(conn, None if status == "all" else status, limit, min_score)
    return [_job_out(job, tz, analysis) for job, analysis in rows]


def get_profile(conn: sqlite3.Connection) -> dict:
    body = analysis_repo.get_profile(conn)
    return {"body_md": body, "updated": bool(body)}


def set_profile(conn: sqlite3.Connection, body_md: str, now: datetime) -> dict:
    if not body_md.strip():
        raise ValueError("body_md must not be empty")
    if len(body_md) > MAX_PROFILE:
        raise ValueError(f"body_md must have at most {MAX_PROFILE} characters")
    analysis_repo.set_profile(conn, body_md, now)
    return {"body_md": body_md, "updated": True}


def update_job_status(
    conn: sqlite3.Connection, job_id: int, status: str, now: datetime, tz: ZoneInfo
) -> dict:
    return _job_out(jobs_repo.set_status(conn, job_id, status, now), tz)


# --- MCP wiring ------------------------------------------------------------------------------------


class ProjectOut(BaseModel):
    id: int
    name: str
    idea_md: str
    status: str
    evaluation: dict | None
    evaluated_at: str | None
    repo_url: str | None
    updated_at: str


class CardIn(BaseModel):
    title: str = Field(description=f"One line, up to {cards_repo.MAX_TITLE} characters")
    description: str = Field(default="", description="Details: context, decisions, links to the PR")
    tags: list[str] = Field(
        default=[], description="Free tags; reuse the project's (get_project) when they fit"
    )


class CardOut(BaseModel):
    id: int
    project_id: int
    title: str
    description: str
    stage: Literal["backlog", "doing", "done"]
    tags: list[str]
    stage_at: str = Field(
        description="When it entered this stage, ISO 8601 in America/Fortaleza (for done: finished)"
    )


class ProjectDetail(ProjectOut):
    tags: list[str] = Field(description="Tags in use on the board, the most used first")
    cards: list[CardOut] = Field(description="The board: backlog, doing, done, each from the top")


class NoteOut(BaseModel):
    id: int
    body: str
    pinned: bool
    updated_at: str


class VoiceSampleOut(BaseModel):
    id: int
    kind: str
    body: str
    created_at: str


MAX_VOICE_SAMPLE = 10_000


def _project_out(project: projects_repo.Project) -> dict:
    return ProjectOut(
        id=project.id,
        name=project.name,
        idea_md=project.idea_md,
        status=project.status,
        evaluation=project.evaluation,
        evaluated_at=project.evaluated_at,
        repo_url=project.repo_url,
        updated_at=project.updated_at,
    ).model_dump()


def get_gap_stats(conn: sqlite3.Connection, now: datetime, days: int = 60) -> list[dict]:
    if not 1 <= days <= 365:
        raise ValueError("days must be between 1 and 365")
    return [g.model_dump() for g in gap_stats(conn, now, days=days)]


def _check_project(conn: sqlite3.Connection, project_id: int) -> None:
    if projects_repo.get_project(conn, project_id) is None:
        raise ValueError(f"project {project_id} not found")


def _filter_day(value: str | None, field: str) -> date | None:
    try:
        return None if value is None else date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field} must be a day, e.g. 2026-11-20") from None


def _stage_at(value: str | None, now: datetime, tz: ZoneInfo) -> datetime | None:
    """When a card entered its column. A day alone is noon of it (or now, if that is in the future)."""
    if value is None:
        return None
    when = _parse(value, tz, "date")
    if len(value) == len("2026-11-20"):
        when = when.replace(hour=12)
        if when.date() == now.astimezone(tz).date():
            when = min(when, now)
    if when > now:
        raise ValueError("date cannot be in the future")
    if when.year < 2000:  # a "zero date" placeholder, which does not even convert between time zones
        raise ValueError("date is too old")
    return when


def get_project(
    conn: sqlite3.Connection,
    project_id: int,
    tz: ZoneInfo,
    stage: str | None = None,
    tag: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
) -> dict:
    project = projects_repo.get_project(conn, project_id)
    if project is None:
        raise ValueError(f"project {project_id} not found")
    if stage is not None:
        cards_repo.check_stage(stage)
    start, end = _filter_day(date_from, "date_from"), _filter_day(date_to, "date_to")
    wanted = cards_repo.normalize_tags([tag or ""])
    board = [
        c
        for c in cards_repo.list_cards(conn, project_id)
        if stage in (None, c.stage)
        and set(wanted) <= set(c.tags)
        and cards_repo.in_days(datetime.fromisoformat(c.stage_at).astimezone(tz).date(), start, end)
    ]
    tags = cards_repo.list_tags(conn, project_id)
    return {**_project_out(project), "tags": tags, "cards": [_card_out(c, tz) for c in board]}


def create_project(
    conn: sqlite3.Connection,
    now: datetime,
    tz: ZoneInfo,
    name: str,
    idea_md: str = "",
    repo_url: str | None = None,
) -> dict:
    name, idea_md = name.strip(), idea_md.strip()
    if not 0 < len(name) <= projects_repo.MAX_NAME or len(idea_md) > projects_repo.MAX_IDEA:
        raise ValueError(
            f"name must have 1 to {projects_repo.MAX_NAME} characters, idea_md up to {projects_repo.MAX_IDEA}"
        )
    project_id = projects_repo.create_project(conn, name, idea_md, now)
    if repo_url:
        projects_repo.update_project(conn, project_id, now, repo_url=repo_url)
    return get_project(conn, project_id, tz)


def _card_out(card: cards_repo.Card, tz: ZoneInfo) -> dict:
    return {
        **{f: getattr(card, f) for f in ("id", "project_id", "title", "description", "stage")},
        "tags": list(card.tags),
        "stage_at": datetime.fromisoformat(card.stage_at).astimezone(tz).isoformat(),
    }


def add_cards(
    conn: sqlite3.Connection,
    project_id: int,
    new: list[CardIn],
    now: datetime,
    tz: ZoneInfo,
    stage: str = "backlog",
    date: str | None = None,
) -> list[dict]:
    _check_project(conn, project_id)
    drafts = [cards_repo.NewCard(c.title, c.description, c.tags) for c in new]
    added = cards_repo.add_cards(conn, project_id, drafts, now, stage, _stage_at(date, now, tz))
    return [_card_out(c, tz) for c in added]


def update_card(conn: sqlite3.Connection, card_id: int, now: datetime, tz: ZoneInfo, changes: dict) -> dict:
    changes = {k: v for k, v in changes.items() if v is not None}
    if not changes:
        raise ValueError("nothing to update: pass title, description, tags, stage, position, after or date")
    stage_at = _stage_at(changes.pop("date", None), now, tz)
    return _card_out(cards_repo.update_card(conn, card_id, now, stage_at=stage_at, **changes), tz)


def update_cards(
    conn: sqlite3.Connection,
    ids: list[int],
    now: datetime,
    tz: ZoneInfo,
    stage: str | None = None,
    date: str | None = None,
    add_tags: list[str] | None = None,
    remove_tags: list[str] | None = None,
) -> list[dict]:
    if stage is None and date is None and not add_tags and not remove_tags:
        raise ValueError("nothing to update: pass stage, date, add_tags or remove_tags")
    updated = cards_repo.update_cards(
        conn,
        ids,
        now,
        stage=stage,
        stage_at=_stage_at(date, now, tz),
        add_tags=add_tags or [],
        remove_tags=remove_tags or [],
    )
    return [_card_out(c, tz) for c in updated]


def delete_card(conn: sqlite3.Connection, card_id: int) -> dict:
    if not cards_repo.delete_card(conn, card_id):
        raise ValueError(f"card {card_id} not found")
    return {"deleted": card_id}


def _note_out(note: notes_repo.Note, tz: ZoneInfo) -> dict:
    updated_at = note.updated_at.astimezone(tz).isoformat()
    return {"id": note.id, "body": note.body, "pinned": note.pinned, "updated_at": updated_at}


def _note_body(body: str) -> str:
    cleaned = notes_repo.clean_body(body)
    if cleaned is None:
        raise ValueError(f"body must have 1 to {notes_repo.MAX_BODY} characters")
    return cleaned


def create_note(conn: sqlite3.Connection, body: str, now: datetime, tz: ZoneInfo) -> dict:
    return _note_out(notes_repo.create_note(conn, _note_body(body), now), tz)


def update_note(conn: sqlite3.Connection, note_id: int, body: str, now: datetime, tz: ZoneInfo) -> dict:
    note = notes_repo.update_note(conn, note_id, _note_body(body), now)
    if note is None:
        raise ValueError(f"note {note_id} not found")
    return _note_out(note, tz)


def delete_note(conn: sqlite3.Connection, note_id: int) -> dict:
    if not notes_repo.delete_note(conn, note_id):
        raise ValueError(f"note {note_id} not found")
    return {"deleted": note_id}


def delete_project(conn: sqlite3.Connection, project_id: int) -> dict:
    if not projects_repo.delete_project(conn, project_id):
        raise ValueError(f"project {project_id} not found")
    return {"deleted": project_id}


def update_project(
    conn: sqlite3.Connection, project_id: int, now: datetime, status: str | None, repo_url: str | None
) -> dict:
    _check_project(conn, project_id)
    return _project_out(projects_repo.update_project(conn, project_id, now, status=status, repo_url=repo_url))


def add_voice_sample(conn: sqlite3.Connection, kind: str, body: str, now: datetime) -> dict:
    body = body.strip()
    if not body or len(body) > MAX_VOICE_SAMPLE:
        raise ValueError(f"body must have 1 to {MAX_VOICE_SAMPLE} characters")
    return asdict(projects_repo.add_voice_sample(conn, kind, body, now))


def list_voice_samples(conn: sqlite3.Connection, kind: str, limit: int) -> list[dict]:
    if not 1 <= limit <= 20:
        raise ValueError("limit must be between 1 and 20")
    if kind not in projects_repo.VOICE_KINDS:
        raise ValueError(f"kind must be one of {', '.join(projects_repo.VOICE_KINDS)}")
    return [asdict(v) for v in projects_repo.list_voice_samples(conn, kind, limit)]


def build_mcp(app: FastAPI) -> MCPServer:
    """Tools read the connection, clock and zone from `app.state` at call time (tests swap the clock)."""
    server = MCPServer(
        "today",
        instructions=(
            "Personal reminders and to-dos of one user in America/Fortaleza. "
            "Times without an offset are local. Use source_key when importing from a document, "
            "so running the import again does not duplicate items. "
            "Job openings (ML/AI roles) are collected every 2 days at 07:00: read them with list_jobs "
            "and triage with update_job_status; applying is always done by the user. "
            "After each collection every new role is scored 0-100 against the user's profile "
            "(get_profile/set_profile): list_jobs(min_score=70) returns the strong ones, best first. "
            "Projects (personal and work), each with a board of cards: create_project, list_projects, "
            "get_project (with its cards), update_project, delete_project, add_cards, "
            "update_card, update_cards, delete_card. "
            "repo_url tells which project a repository belongs to. A task being worked on is a card in "
            "doing, moved to done when finished; items are only for what has a date. "
            "Free notes: list_notes, create_note, update_note, delete_note. get_gap_stats tells which "
            "gaps repeat in the jobs the user cares about; list_voice_samples/add_voice_sample hold "
            "texts the user approved, to write in their voice. "
            "The study roadmap is one ordered list of steps without dates, in stages: get_roadmap gives "
            "the next step; when the user says they finished something, complete_step with a note in "
            "the user's own words (ask for it, never write it for them) or skip_note; save_stage edits "
            "the plan; export_notes returns the notes as markdown files. "
            "Study tracks (courses, certifications, books): upsert_track/list_tracks/get_track; every study "
            "item belongs to a track, so pass track_id when creating items from a study plan. "
            "Study items never notify and only show in get_track and the Studies tab. Certification "
            "tracks also keep practice-exam scores (add_attempt) and an error notebook "
            "(add_error, list_errors)."
        ),
    )
    state = app.state

    def tz() -> ZoneInfo:
        return state.settings.tz

    def guarded(fn, *args):
        try:
            return fn(*args)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc

    @server.tool(
        name="list_items",
        description=(
            "Open items split into late, today and the next `days` days, plus items done today. "
            "Study items are not here: read them with get_track."
        ),
    )
    def list_items_tool(days: int = 7) -> ItemsByBucket:
        return ItemsByBucket(**guarded(list_items, state.conn, state.clock(), tz(), days))

    @server.tool(
        name="create_items",
        description=f"Create up to {MAX_BATCH} items. Items whose source_key already exists are skipped.",
    )
    def create_items_tool(items: list[DraftIn]) -> CreateResult:
        return CreateResult(**guarded(create_items, state.conn, items, state.clock(), tz()))

    @server.tool(
        name="complete_item",
        description="Mark an item as done. Doing it twice keeps the first completion time.",
    )
    def complete_item_tool(id: int) -> ItemOut:
        return ItemOut(**guarded(complete_item, state.conn, id, state.clock(), tz()))

    @server.tool(name="reopen_item", description="Reopen an item that was marked as done.")
    def reopen_item_tool(id: int) -> ItemOut:
        return ItemOut(**guarded(reopen_item, state.conn, id, tz()))

    @server.tool(
        name="update_item",
        description=(
            "Edit an item: pass only what changes. Times are ISO 8601 (local if no offset). notes='' clears "
            "the notes. reminders replaces the reminders not sent yet. track_id assigns the item to a study "
            "track, where it never notifies; track_id=0 takes it out (pass reminders if it should notify)."
        ),
    )
    def update_item_tool(
        id: int,
        title: str | None = None,
        due_at: str | None = None,
        notes: str | None = None,
        reminders: list[str] | None = None,
        track_id: int | None = None,
    ) -> ItemOut:
        return ItemOut(
            **guarded(
                update_item, state.conn, id, state.clock(), tz(), title, due_at, notes, reminders, track_id
            )
        )

    @server.tool(name="delete_item", description="Delete an item and its reminders. Cannot be undone.")
    def delete_item_tool(id: int) -> Deleted:
        return Deleted(**guarded(delete_item, state.conn, id))

    @server.tool(
        name="list_jobs",
        description=(
            "Collected job openings with their analysis (score 0-100, gaps, verdict), newest first. "
            "status: new, analyzed, dismissed, interested, applied or all; default new, or all when "
            f"min_score is given. min_score: only analyzed jobs at or above it, best first. limit: 1 to "
            f"{MAX_JOBS}."
        ),
    )
    def list_jobs_tool(
        status: str | None = None, limit: int = 30, min_score: int | None = None
    ) -> list[JobOut]:
        return [JobOut(**j) for j in guarded(list_jobs, state.conn, tz(), status, limit, min_score)]

    @server.tool(
        name="update_job_status",
        description="Set a job's status: new, analyzed, dismissed, interested or applied.",
    )
    def update_job_status_tool(id: int, status: str) -> JobOut:
        return JobOut(**guarded(update_job_status, state.conn, id, status, state.clock(), tz()))

    @server.tool(
        name="get_profile",
        description="The user's profile (markdown) that new jobs are scored against. Empty: analysis is off.",
    )
    def get_profile_tool() -> Profile:
        return Profile(**get_profile(state.conn))

    @server.tool(
        name="set_profile",
        description=(
            "Replace the whole profile (markdown): experience, skills, projects, preferences (seniority, "
            "target companies, remote/onsite cities). Read it with get_profile first and send it back edited."
        ),
    )
    def set_profile_tool(body_md: str) -> Profile:
        return Profile(**guarded(set_profile, state.conn, body_md, state.clock()))

    @server.tool(
        name="get_gap_stats",
        description=(
            "Gaps that repeat in the jobs analyzed in the last `days` (dismissed excluded), heaviest first. "
            "weight: 3 per job marked interested/applied, 2 if score >= 70, else 1. The market signal for "
            "choosing or scoping portfolio projects."
        ),
    )
    def get_gap_stats_tool(days: int = 60) -> list[GapStat]:
        return [GapStat(**g) for g in guarded(get_gap_stats, state.conn, state.clock(), days)]

    @server.tool(
        name="list_projects",
        description="Projects (idea, active, done, dropped), most recently updated first, without cards.",
    )
    def list_projects_tool(status: str | None = None) -> list[ProjectOut]:
        projects = guarded(projects_repo.list_projects, state.conn, status)
        return [ProjectOut(**_project_out(p)) for p in projects]

    @server.tool(
        name="get_project",
        description=(
            "One project: board cards, tags in use, idea and its evaluation. Card filters, combined: "
            "stage, tag, and the days (YYYY-MM-DD) they entered their current stage. Only date_from: that "
            "day. Both: the interval. Only date_to: up to that day. What was finished on a day: stage='done' "
            "and date_from."
        ),
    )
    def get_project_tool(
        id: int,
        stage: str | None = None,
        tag: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> ProjectDetail:
        return ProjectDetail(**guarded(get_project, state.conn, id, tz(), stage, tag, date_from, date_to))

    @server.tool(
        name="create_project",
        description=(
            "Create a project. Only a name: an active project with an empty board. With idea_md it starts as "
            "an idea; the user asks for its evaluation in the Projects tab. Check list_projects first."
        ),
    )
    def create_project_tool(name: str, idea_md: str = "", repo_url: str | None = None) -> ProjectDetail:
        return ProjectDetail(
            **guarded(create_project, state.conn, state.clock(), tz(), name, idea_md, repo_url)
        )

    @server.tool(
        name="add_cards",
        description=(
            f"Add cards (up to {cards_repo.MAX_LINES}) to the top of a column of a project's board. stage: "
            "backlog (default), doing (work started) or done. date (day or ISO 8601, local): when they "
            "entered it, if not now, e.g. to record something finished last week."
        ),
    )
    def add_cards_tool(
        project_id: int, cards: list[CardIn], stage: str = "backlog", date: str | None = None
    ) -> list[CardOut]:
        added = guarded(add_cards, state.conn, project_id, cards, state.clock(), tz(), stage, date)
        return [CardOut(**c) for c in added]

    @server.tool(
        name="update_card",
        description=(
            "Edit a card: pass only what changes. stage: backlog, doing or done. A card that changes stage "
            "goes to the top; to place it, pass after (id of the card that stays right above it, 0 = top) or "
            "position (1 = top, counting the whole column, not a filtered list). tags replaces them all ([] "
            "clears); description replaces the whole text. date (day or ISO 8601, local): when it entered "
            "its stage, if not now."
        ),
    )
    def update_card_tool(
        id: int,
        title: str | None = None,
        description: str | None = None,
        tags: list[str] | None = None,
        stage: str | None = None,
        position: int | None = None,
        after: int | None = None,
        date: str | None = None,
    ) -> CardOut:
        changes = {
            "title": title,
            "description": description,
            "tags": tags,
            "stage": stage,
            "position": position,
            "after": after,
            "date": date,
        }
        return CardOut(**guarded(update_card, state.conn, id, state.clock(), tz(), changes))

    @server.tool(
        name="update_cards",
        description=(
            f"The same change to several cards (up to {cards_repo.MAX_LINES} ids), all or none: stage, the "
            "date they entered it (day or ISO 8601, local), tags to add or remove. Cards that change stage "
            "go to the top of it, in the given order; those already there stay where they are."
        ),
    )
    def update_cards_tool(
        ids: list[int],
        stage: str | None = None,
        date: str | None = None,
        add_tags: list[str] | None = None,
        remove_tags: list[str] | None = None,
    ) -> list[CardOut]:
        updated = guarded(
            update_cards, state.conn, ids, state.clock(), tz(), stage, date, add_tags, remove_tags
        )
        return [CardOut(**c) for c in updated]

    @server.tool(name="delete_card", description="Delete a card. Cannot be undone.")
    def delete_card_tool(id: int) -> Deleted:
        return Deleted(**guarded(delete_card, state.conn, id))

    @server.tool(name="list_notes", description="The user's free notes: pinned first, then last edited.")
    def list_notes_tool() -> list[NoteOut]:
        return [NoteOut(**_note_out(n, tz())) for n in notes_repo.list_notes(state.conn)]

    @server.tool(
        name="create_note", description=f"Create a free note (up to {notes_repo.MAX_BODY} characters)."
    )
    def create_note_tool(body: str) -> NoteOut:
        return NoteOut(**guarded(create_note, state.conn, body, state.clock(), tz()))

    @server.tool(name="update_note", description="Replace the whole text of a note.")
    def update_note_tool(id: int, body: str) -> NoteOut:
        return NoteOut(**guarded(update_note, state.conn, id, body, state.clock(), tz()))

    @server.tool(name="delete_note", description="Delete a note. Cannot be undone.")
    def delete_note_tool(id: int) -> Deleted:
        return Deleted(**guarded(delete_note, state.conn, id))

    @server.tool(
        name="update_project",
        description="Set a project's status (idea, active, done, dropped) and/or its repository URL.",
    )
    def update_project_tool(id: int, status: str | None = None, repo_url: str | None = None) -> ProjectOut:
        return ProjectOut(**guarded(update_project, state.conn, id, state.clock(), status, repo_url))

    @server.tool(
        name="delete_project",
        description=(
            "Delete a project with all its cards. Cannot be undone: only when the user asks for it. To just "
            "close a project, use update_project with status done or dropped."
        ),
    )
    def delete_project_tool(id: int) -> Deleted:
        return Deleted(**guarded(delete_project, state.conn, id))

    @server.tool(
        name="list_voice_samples",
        description=(
            "Texts the user approved, newest first, to imitate their voice when writing for them "
            "(kind: linkedin_post). Empty: there is no reference yet; write the first one together."
        ),
    )
    def list_voice_samples_tool(kind: str = "linkedin_post", limit: int = 5) -> list[VoiceSampleOut]:
        return [VoiceSampleOut(**v) for v in guarded(list_voice_samples, state.conn, kind, limit)]

    @server.tool(
        name="add_voice_sample",
        description="Store an approved text (e.g. the final LinkedIn post) as a voice reference.",
    )
    def add_voice_sample_tool(kind: str, body: str) -> VoiceSampleOut:
        return VoiceSampleOut(**guarded(add_voice_sample, state.conn, kind, body, state.clock()))

    @server.tool(
        name="get_roadmap",
        description=(
            "The study roadmap: every stage with its progress, the next step, and the steps of `stage` in "
            "order (default: the stage of the next step). A done step with an empty note had it skipped."
        ),
    )
    def get_roadmap_tool(stage: str | None = None) -> RoadmapOut:
        return RoadmapOut(**guarded(get_roadmap, state.conn, tz(), stage))

    @server.tool(
        name="save_stage",
        description=(
            "Create or replace one stage of the roadmap. steps is the whole stage, in order. Running it "
            "again changes nothing; progress and notes are never touched. A step sent in another stage "
            "moves there. An untouched step left out is removed; one that is done or has a note is an "
            "error and nothing is saved."
        ),
    )
    def save_stage_tool(key: str, title: str, position: int, steps: list[StepDraft]) -> RoadmapOut:
        return RoadmapOut(**guarded(save_stage, state.conn, state.clock(), tz(), key, title, position, steps))

    @server.tool(
        name="complete_step",
        description=(
            "Mark a roadmap step as done with the user's own note (markdown). Without a note, pass "
            "skip_note=true. On a done step a new note replaces the old one and the date stays."
        ),
    )
    def complete_step_tool(key: str, note: str = "", skip_note: bool = False) -> StepOut:
        return StepOut(**guarded(complete_step, state.conn, state.clock(), tz(), key, note, skip_note))

    @server.tool(name="reopen_step", description="Reopen a roadmap step. Its note stays.")
    def reopen_step_tool(key: str) -> StepOut:
        return StepOut(**guarded(reopen_step, state.conn, state.clock(), tz(), key))

    @server.tool(
        name="export_notes",
        description=(
            "The written notes of the roadmap, or of one stage, as markdown files {path, content}, to "
            "save in the user's study repository."
        ),
    )
    def export_notes_tool(stage: str | None = None) -> list[NoteFileOut]:
        return [NoteFileOut(**f) for f in guarded(export_notes, state.conn, stage)]

    @server.tool(
        name="upsert_track",
        description=(
            "Create or update a study track by its short key (e.g. 'MC'). kind: course, certification or "
            "book. On an existing track an omitted field keeps its value; '' clears target_date/url; "
            "domains (certifications) replaces the list, [] clears it. status: active, paused, done, dropped."
        ),
    )
    def upsert_track_tool(
        key: str,
        name: str,
        kind: str,
        target_date: str | None = None,
        url: str | None = None,
        status: str | None = None,
        domains: list[DomainIn] | None = None,
    ) -> TrackOut:
        return TrackOut(
            **guarded(
                upsert_track,
                state.conn,
                state.clock(),
                tz(),
                key,
                name,
                kind,
                target_date,
                url,
                status,
                domains,
            )
        )

    @server.tool(
        name="list_tracks",
        description="Study tracks with the given status (default active; 'all' for every track).",
    )
    def list_tracks_tool(status: str = "active") -> list[TrackOut]:
        return [TrackOut(**t) for t in guarded(list_tracks, state.conn, status)]

    @server.tool(
        name="get_track",
        description="One study track with its domains, progress (done/total items) and open items.",
    )
    def get_track_tool(id: int) -> TrackDetail:
        return TrackDetail(**guarded(get_track, state.conn, id, tz()))

    @server.tool(
        name="add_attempt",
        description=(
            "Record a practice exam on a certification track: total score and, optionally, by_domain "
            "{code: [correct, total]} (any subset of the track's domains). Sending the same source again "
            "updates that attempt. taken_at: YYYY-MM-DD. scaled: the 100-1000 score when the exam gives one."
        ),
    )
    def add_attempt_tool(
        track_id: int,
        source: str,
        taken_at: str,
        correct: int,
        total: int,
        by_domain: dict[str, list[int]] | None = None,
        scaled: int | None = None,
        notes: str | None = None,
    ) -> AttemptOut:
        fields = dict(
            source=source,
            taken_at=taken_at,
            correct=correct,
            total=total,
            by_domain=by_domain,
            scaled=scaled,
            notes=notes,
        )
        return AttemptOut(**guarded(lambda: add_attempt(state.conn, state.clock(), track_id, **fields)))

    @server.tool(
        name="list_attempts", description="Practice exams of a track, oldest first (to see the trend)."
    )
    def list_attempts_tool(track_id: int) -> list[AttemptOut]:
        return [AttemptOut(**_attempt_out(a)) for a in guarded(notebook.list_attempts, state.conn, track_id)]

    @server.tool(
        name="add_error",
        description=(
            "Add a missed question to a certification track's error notebook. Required: origin (which exam), "
            "task (e.g. '4.2', its domain must be one of the track's) and rule (the line to reread "
            "before the exam). Optional: skill, scenario (1-2 lines), keywords, chosen, chosen_why, "
            "correct_answer, others_why, error_type (knowledge, reading or trap), attempt_id."
        ),
    )
    def add_error_tool(
        track_id: int,
        origin: str,
        task: str,
        rule: str,
        attempt_id: int | None = None,
        skill: str | None = None,
        scenario: str | None = None,
        keywords: str | None = None,
        chosen: str | None = None,
        chosen_why: str | None = None,
        correct_answer: str | None = None,
        others_why: str | None = None,
        error_type: str | None = None,
    ) -> ErrorOut:
        fields = dict(
            origin=origin,
            task=task,
            rule=rule,
            attempt_id=attempt_id,
            skill=skill,
            scenario=scenario,
            keywords=keywords,
            chosen=chosen,
            chosen_why=chosen_why,
            correct_answer=correct_answer,
            others_why=others_why,
            error_type=error_type,
        )
        return ErrorOut(**guarded(lambda: add_error(state.conn, state.clock(), track_id, **fields)))

    @server.tool(
        name="update_error",
        description="Edit an error in the notebook: pass only what changes (same fields as add_error).",
    )
    def update_error_tool(
        id: int,
        origin: str | None = None,
        task: str | None = None,
        rule: str | None = None,
        attempt_id: int | None = None,
        skill: str | None = None,
        scenario: str | None = None,
        keywords: str | None = None,
        chosen: str | None = None,
        chosen_why: str | None = None,
        correct_answer: str | None = None,
        others_why: str | None = None,
        error_type: str | None = None,
    ) -> ErrorOut:
        changes = dict(
            origin=origin,
            task=task,
            rule=rule,
            attempt_id=attempt_id,
            skill=skill,
            scenario=scenario,
            keywords=keywords,
            chosen=chosen,
            chosen_why=chosen_why,
            correct_answer=correct_answer,
            others_why=others_why,
            error_type=error_type,
        )
        return ErrorOut(**guarded(lambda: update_error(state.conn, id, **changes)))

    @server.tool(
        name="list_errors",
        description="Errors of a track by domain and task. reviewed=false: still to review. task: '4.2'.",
    )
    def list_errors_tool(
        track_id: int, reviewed: bool | None = None, task: str | None = None
    ) -> list[ErrorOut]:
        errors = guarded(notebook.list_errors, state.conn, track_id, reviewed, task)
        return [ErrorOut(**_error_out(e)) for e in errors]

    @server.tool(
        name="set_error_reviewed", description="Mark an error as reviewed (or not, with reviewed=false)."
    )
    def set_error_reviewed_tool(id: int, reviewed: bool = True) -> ErrorOut:
        return ErrorOut(**guarded(set_error_reviewed, state.conn, id, reviewed, state.clock()))

    return server


class BearerGuard:
    """ASGI wrapper: 401 unless `Authorization: Bearer <token>` matches (constant-time comparison)."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.expected = f"Bearer {token}".encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = dict(scope.get("headers", []))
        if not hmac.compare_digest(headers.get(b"authorization", b""), self.expected):
            response = JSONResponse(
                {"error": "unauthorized"}, status_code=401, headers={"WWW-Authenticate": "Bearer"}
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


def mount_mcp(app: FastAPI, token: str) -> MCPServer:
    server = build_mcp(app)
    # host="0.0.0.0" turns off the SDK's localhost-only Host check: the app is served as today.diegoponte.dev
    # and the bearer token is the protection.
    mcp_app = server.streamable_http_app(
        streamable_http_path="/mcp", stateless_http=True, json_response=True, host="0.0.0.0"
    )
    (route,) = [r for r in mcp_app.routes if getattr(r, "path", None) == "/mcp"]
    app.router.add_route("/mcp", BearerGuard(route.endpoint, token), methods=["GET", "POST", "DELETE"])
    return server
