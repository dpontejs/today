"""Layout rules that only break on real iOS Safari (headless Chromium does not reproduce them)."""

import re
from pathlib import Path

CSS = (Path(__file__).parents[1] / "src/today/static/app.css").read_text()


def rule(selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{([^}]*)\}", CSS)
    assert match, f"no CSS rule for {selector}"
    return match.group(1)


def test_datetime_input_cannot_overflow_on_ios():
    """iOS gives datetime-local an intrinsic min width ("10 Nov 2026 at 21:00") that ignores width: 100%."""
    body = rule('input[type="datetime-local"]')
    assert "-webkit-appearance: none" in body
    assert "min-width: 0" in body
    assert "white-space: nowrap" in body  # wrapped, the 50px line-height doubled the field's height


def test_add_form_gives_date_a_full_row():
    """The date gets the whole width: its iOS label ("10 Nov 2026 at 21:00") is the widest thing in the form,
    and the submit label is longer in Portuguese (CRIAR)."""
    assert '"date date"' in rule(".add")
    assert "grid-area: date" in rule(".add-date")
    template = (Path(__file__).parents[1] / "src/today/templates/today.html").read_text()
    assert 'class="add-date"' in template


def media_block(query: str) -> str:
    start = CSS.index(f"@media {query}" + " {")
    depth, i = 0, CSS.index("{", start)
    for j in range(i, len(CSS)):
        depth += {"{": 1, "}": -1}.get(CSS[j], 0)
        if depth == 0:
            return CSS[i + 1 : j]
    raise AssertionError(f"unclosed {query}")


def rule_in(css: str, selector: str) -> str:
    match = re.search(r"(?:^|[\s}])" + re.escape(selector) + r"\s*\{([^}]*)\}", css)
    assert match, f"no CSS rule for {selector}"
    return match.group(1)


def test_nav_is_bottom_bar_on_phone():
    """Installed on an iPhone, the bar must clear the home indicator."""
    body = rule(".nav")
    assert "position: fixed" in body and "bottom: 0" in body
    assert "env(safe-area-inset-bottom)" in body


def test_capture_sits_above_nav():
    assert "var(--nav-h)" in rule(".capture").split("bottom:")[1].split(";")[0]


def test_desktop_sidebar_and_reading_width():
    desktop = media_block("(min-width: 900px)")
    nav = rule_in(desktop, ".nav")
    assert "position: fixed" in nav or "position: sticky" in nav
    assert "left: 0" in nav
    assert "max-width" in rule_in(desktop, ".board")


def test_split_columns_scroll_to_the_bottom_of_the_viewport():
    """The detail panel used `max-height: calc(100dvh - 48px)` but starts below the page header, so its last
    lines (the action buttons) sat under the fold. On desktop the wide board is exactly one viewport tall and
    each column scrolls on its own down to the bottom edge."""
    assert "max-height: calc(100dvh" not in CSS
    wide = rule(".board.board-wide")
    assert "height: 100dvh" in wide
    split = rule(".board-wide .split")
    assert "flex: 1" in split and "min-height: 0" in split
    for column in (".board-wide .split-list", ".board-wide .split-detail"):
        assert "overflow-y: auto" in rule(column)


def test_study_days_left_sits_under_the_title():
    """With the days left in the pills column the track names were squeezed into three lines."""
    template = (Path(__file__).parents[1] / "src/today/templates/_studies_split.html").read_text()
    pills = template[template.index('class="job-pills"') :].split("</span></span>")[0]
    assert "when(" not in pills
