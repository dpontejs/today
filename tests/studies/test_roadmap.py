from datetime import UTC, datetime, timedelta

import pytest

from today.studies import roadmap
from today.studies.roadmap import StepIn

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)


def step(key: str, lane: str = "eng", kind: str = "reading", title: str = "") -> StepIn:
    return StepIn(key=key, lane=lane, kind=kind, title=title or key.upper())


@pytest.fixture
def two_stages(conn):
    # Saved out of order on purpose: the order comes from `position`, not from the insertion.
    roadmap.save_stage(conn, NOW, "E2", "Architecture", 2, [step("fas-1")])
    roadmap.save_stage(conn, NOW, "E1", "Principles", 1, [step("esm-5"), step("ger-1", "ml")])
    return conn


def keys(conn) -> list[str]:
    return [s.key for s in roadmap.list_steps(conn)]


def test_next_step_follows_stage_then_position(two_stages):
    assert keys(two_stages) == ["esm-5", "ger-1", "fas-1"]
    seen = []
    while current := roadmap.next_step(two_stages):
        seen.append(current.key)
        roadmap.complete(two_stages, NOW, current.key, note="ok")
    assert seen == ["esm-5", "ger-1", "fas-1"]


def test_completing_out_of_order_keeps_the_next_step(two_stages):
    roadmap.complete(two_stages, NOW, "fas-1", note="ok")
    assert roadmap.next_step(two_stages).key == "esm-5"


def test_save_stage_twice_changes_nothing(two_stages):
    before = roadmap.list_steps(two_stages)
    roadmap.save_stage(
        two_stages, NOW + timedelta(days=1), "E1", "Principles", 1, [step("esm-5"), step("ger-1", "ml")]
    )
    assert roadmap.list_steps(two_stages) == before


def test_save_stage_keeps_progress_and_notes(two_stages):
    done = roadmap.complete(two_stages, NOW, "esm-5", note="cohesion")
    roadmap.save_stage(
        two_stages, NOW, "E1", "Principles", 1, [step("ger-1", "ml"), step("esm-5", title="New title")]
    )
    saved = roadmap.get_step(two_stages, "esm-5")
    assert (saved.title, saved.note_md, saved.done_at) == ("New title", "cohesion", done.done_at)
    assert keys(two_stages) == ["ger-1", "esm-5", "fas-1"]


def test_save_stage_moves_a_step_from_another_stage(two_stages):
    roadmap.complete(two_stages, NOW, "ger-1", note="kept")
    roadmap.save_stage(two_stages, NOW, "E2", "Architecture", 2, [step("fas-1"), step("ger-1", "ml")])
    moved = roadmap.get_step(two_stages, "ger-1")
    assert (moved.stage_key, moved.note_md) == ("E2", "kept")


def test_save_stage_removes_only_untouched_steps(two_stages):
    roadmap.save_stage(two_stages, NOW, "E1", "Principles", 1, [step("esm-5")])
    assert roadmap.get_step(two_stages, "ger-1") is None

    roadmap.complete(two_stages, NOW, "esm-5", note="cohesion")
    roadmap.reopen(two_stages, NOW, "esm-5")  # open again, but it has a note
    with pytest.raises(ValueError, match="esm-5"):
        roadmap.save_stage(two_stages, NOW, "E1", "Renamed", 1, [step("other")])
    assert keys(two_stages) == ["esm-5", "fas-1"]
    assert roadmap.list_stages(two_stages)[0].title == "Principles"


@pytest.mark.parametrize(
    "steps",
    [
        [step("a"), step("a")],
        [step("Not A Key")],
        [step("a", lane="math")],
        [step("a", kind="video")],
        [step("a", title=" ")],
        [],
    ],
)
def test_save_stage_rejects_bad_steps(conn, steps):
    with pytest.raises(ValueError):
        roadmap.save_stage(conn, NOW, "E1", "Principles", 1, steps)
    assert roadmap.list_stages(conn) == []


def test_complete_needs_a_note_or_an_explicit_skip(two_stages):
    with pytest.raises(ValueError, match="note"):
        roadmap.complete(two_stages, NOW, "esm-5", note="  ")
    assert roadmap.get_step(two_stages, "esm-5").done_at is None
    skipped = roadmap.complete(two_stages, NOW, "esm-5", skip_note=True)
    assert skipped.done_at and skipped.note_md == ""


def test_note_can_be_written_after_a_skip(two_stages):
    first = roadmap.complete(two_stages, NOW, "esm-5", skip_note=True)
    later = roadmap.complete(two_stages, NOW + timedelta(days=2), "esm-5", note="now I know")
    assert (later.note_md, later.done_at) == ("now I know", first.done_at)


def test_skip_never_erases_a_note(two_stages):
    roadmap.complete(two_stages, NOW, "esm-5", note="cohesion")
    assert roadmap.complete(two_stages, NOW, "esm-5", skip_note=True).note_md == "cohesion"


def test_reopen_keeps_the_note(two_stages):
    roadmap.complete(two_stages, NOW, "esm-5", note="cohesion")
    reopened = roadmap.reopen(two_stages, NOW, "esm-5")
    assert (reopened.done_at, reopened.note_md) == (None, "cohesion")


def test_unknown_step_is_none(conn):
    assert roadmap.complete(conn, NOW, "nope", note="x") is None
    assert roadmap.reopen(conn, NOW, "nope") is None


def test_export_has_one_file_per_note(two_stages):
    roadmap.complete(two_stages, NOW, "esm-5", note="cohesion")
    roadmap.complete(two_stages, NOW, "ger-1", skip_note=True)
    roadmap.complete(two_stages, NOW, "fas-1", note="trade-offs")
    files = roadmap.export_notes(two_stages)
    assert [f.path for f in files] == ["notas/E1/esm-5.md", "notas/E2/fas-1.md"]
    assert files[0].content == "# ESM-5\n\n> E1 — Principles · eng · reading\n\ncohesion\n"
    assert [f.path for f in roadmap.export_notes(two_stages, "E2")] == ["notas/E2/fas-1.md"]
