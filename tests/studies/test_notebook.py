import sqlite3
from datetime import UTC, datetime

import pytest

from today.studies import notebook as nb
from today.studies import repo as sr

NOW = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
DOMAINS = [sr.Domain(c, f"Domain {c}", 25.0) for c in ("1", "2", "3", "4")]


@pytest.fixture
def cert(conn: sqlite3.Connection) -> int:
    return sr.upsert_track(conn, NOW, key="CERT", name="Some Cert", kind="certification", domains=DOMAINS).id


def attempt(conn, track_id, **kw):
    args = {"source": "Diagnostic", "taken_at": "2026-11-26", "correct": 12, "total": 20} | kw
    return nb.add_attempt(conn, NOW, track_id=track_id, **args)


def error(conn, track_id, **kw):
    args = {"origin": "Diagnostic", "task": "4.2", "rule": "Interruptible training → Spot"} | kw
    return nb.add_error(conn, NOW, track_id=track_id, **args)


def test_add_attempt_same_source_updates(conn, cert):
    first = attempt(conn, cert, by_domain={"1": [1, 5]})
    again = attempt(conn, cert, correct=14, by_domain={"1": [2, 5], "4": [3, 5]})
    assert first.id == again.id
    (only,) = nb.list_attempts(conn, cert)
    assert (only.correct, only.by_domain) == (14, {"1": [2, 5], "4": [3, 5]})


def test_attempt_rejects_unknown_domain_code(conn, cert):
    with pytest.raises(ValueError, match="domain"):
        attempt(conn, cert, by_domain={"9": [1, 5]})
    assert nb.list_attempts(conn, cert) == []


def test_attempt_rejects_correct_above_total(conn, cert):
    with pytest.raises(ValueError):
        attempt(conn, cert, correct=21)
    with pytest.raises(ValueError):
        attempt(conn, cert, by_domain={"1": [6, 5]})
    with pytest.raises(ValueError):
        attempt(conn, cert, by_domain={"1": [-1, 5]})


def test_attempt_rejects_zero_total(conn, cert):
    with pytest.raises(ValueError):
        attempt(conn, cert, correct=0, total=0)
    with pytest.raises(ValueError):
        attempt(conn, cert, by_domain={"1": [0, 0]})


def test_attempt_date_is_canonical(conn, cert):
    assert attempt(conn, cert, taken_at="20261126").taken_at == "2026-11-26"
    with pytest.raises(ValueError):
        attempt(conn, cert, source="other", taken_at="26/11/2026")


def test_add_error_requires_origin_task_rule(conn, cert):
    for missing in ("origin", "task", "rule"):
        with pytest.raises(ValueError, match=missing):
            error(conn, cert, **{missing: "  "})
    assert nb.list_errors(conn, cert) == []


def test_error_task_outside_domains_fails(conn, cert):
    with pytest.raises(ValueError, match="domain"):
        error(conn, cert, task="7.1")


def test_task_without_dot_is_its_own_domain(conn, cert):
    assert error(conn, cert, task="4").domain == "4"
    assert error(conn, cert, task="1.3.6").domain == "1"


def test_attempts_and_errors_only_on_certification_tracks(conn):
    book = sr.upsert_track(conn, NOW, key="BOOK", name="A Book", kind="book").id
    with pytest.raises(ValueError, match="certification"):
        attempt(conn, book)
    with pytest.raises(ValueError, match="certification"):
        error(conn, book, task="1")
    with pytest.raises(ValueError, match="not found"):
        attempt(conn, 999)


def test_error_attempt_must_be_same_track(conn, cert):
    other = sr.upsert_track(conn, NOW, key="OTHER", name="Other", kind="certification").id
    foreign = attempt(conn, other)
    with pytest.raises(ValueError, match="attempt"):
        error(conn, cert, attempt_id=foreign.id)
    mine = attempt(conn, cert)
    assert error(conn, cert, attempt_id=mine.id).attempt_id == mine.id


def test_error_counts_by_domain_and_type(conn, cert):
    error(conn, cert, task="4.2", error_type="knowledge")
    error(conn, cert, task="4.3", error_type="trap")
    error(conn, cert, task="1.1", error_type="knowledge")
    reviewed = error(conn, cert, task="1.1")
    nb.set_reviewed(conn, reviewed.id, True, NOW)
    assert nb.error_counts(conn, cert) == {
        "by_domain": {"1": 2, "4": 2},
        "by_type": {"knowledge": 2, "trap": 1, "unset": 1},
        "pending": 3,
    }


def test_mark_reviewed_toggles_and_filters(conn, cert):
    a = error(conn, cert, task="4.2")
    error(conn, cert, task="1.1")
    assert nb.set_reviewed(conn, a.id, True, NOW).reviewed_at is not None
    assert [e.task for e in nb.list_errors(conn, cert, reviewed=False)] == ["1.1"]
    assert [e.task for e in nb.list_errors(conn, cert, reviewed=True)] == ["4.2"]
    assert [e.task for e in nb.list_errors(conn, cert, task="4.2")] == ["4.2"]
    assert nb.set_reviewed(conn, a.id, False, NOW).reviewed_at is None
    assert nb.set_reviewed(conn, 999, True, NOW) is None


def test_update_error_validates_type(conn, cert):
    e = error(conn, cert)
    assert nb.update_error(conn, e.id, error_type="reading", chosen="Savings Plans").chosen == "Savings Plans"
    with pytest.raises(ValueError, match="error_type"):
        nb.update_error(conn, e.id, error_type="bad luck")
    with pytest.raises(ValueError, match="domain"):
        nb.update_error(conn, e.id, task="9.1")
    assert nb.update_error(conn, 999, rule="x") is None


def test_resending_attempt_keeps_scaled_and_notes(conn, cert):
    attempt(conn, cert, scaled=700, notes="timed, no breaks")
    again = attempt(conn, cert, correct=13)
    assert (again.correct, again.scaled, again.notes) == (13, 700, "timed, no breaks")
