"""The app's areas, declared once. Every page gets them through a Jinja context processor.

An area is a link in the bottom bar (phone) and in the sidebar (desktop). An area with `tabs` groups several
pages: they show at the top of those pages on the phone and under the area in the sidebar."""

from dataclasses import dataclass

from fastapi import Request


@dataclass(frozen=True)
class Section:
    path: str
    label_key: str
    # Other paths that render this section's page, e.g. the Today page re-rendered by a failed POST /items.
    also: tuple[str, ...] = ()
    tabs: tuple["Section", ...] = ()


AREAS: list[Section] = [
    Section(
        path="/",
        label_key="tab_routine",
        tabs=(
            Section(path="/", label_key="tab_today", also=("/items",)),
            Section(path="/calendar", label_key="tab_calendar"),
            Section(path="/notes", label_key="tab_notes"),
        ),
    ),
    Section(path="/projects", label_key="tab_projects"),
    Section(path="/studies", label_key="tab_studies"),
    Section(path="/jobs", label_key="tab_jobs"),
]


def _matches(prefix: str, path: str) -> bool:
    if prefix == "/":  # the root is a prefix of everything; only the exact path counts
        return path == "/"
    return path == prefix or path.startswith(prefix + "/")


def is_active(section: Section, path: str) -> bool:
    if section.tabs:
        return any(is_active(tab, path) for tab in section.tabs)
    return any(_matches(p, path) for p in (section.path, *section.also))


def nav_context(request: Request) -> dict:
    """Jinja context processor: (area, is it active, [(tab, is it the current page)])."""
    path = request.url.path
    return {"nav_areas": [(a, is_active(a, path), [(t, is_active(t, path)) for t in a.tabs]) for a in AREAS]}
