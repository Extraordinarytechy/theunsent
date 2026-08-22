"""Tests for the Humanity Ledger (LocalLedger backend)."""

import os
import pytest

from agent.memory import LocalLedger, DuplicateDateError, compute_coverage, get_ledger
from agent.models import LedgerEntry


def _entry(date, source="apollo-11-1969", era="1900s", theme="wonder",
           narrative="explorer", geography="Outer Space", role="astronaut"):
    return LedgerEntry(
        artifact_id="a-" + date,
        generation_date=date,
        subject_id=source,
        subject=source,
        era=era,
        geography=geography,
        role=role,
        relationship="to a sibling",
        emotional_theme=theme,
        narrative_perspective=narrative,
        letter_type="to the future",
        novelty_score=0.9,
        title="t",
        status="published",
        source_id=source,
        created_at=date + "T06:00:00Z",
    )


@pytest.fixture
def ledger(tmp_path):
    return LocalLedger(str(tmp_path / "ledger.json"))


def test_put_and_read_back(ledger):
    assert ledger.put(_entry("2026-01-01")) is True
    assert ledger.count() == 1
    got = ledger.get_by_date("2026-01-01")
    assert got is not None
    assert got.source_id == "apollo-11-1969"


def test_recent_is_most_recent_first(ledger):
    ledger.put(_entry("2026-01-01"))
    ledger.put(_entry("2026-01-03"))
    ledger.put(_entry("2026-01-02"))
    recent = ledger.recent(limit=2)
    assert [e.generation_date for e in recent] == ["2026-01-03", "2026-01-02"]


def test_idempotent_put_returns_false_on_duplicate(ledger):
    assert ledger.put(_entry("2026-01-01")) is True
    # Same date again with idempotent=True -> no-op, returns False.
    assert ledger.put(_entry("2026-01-01", source="voyager-golden-record-1977")) is False
    assert ledger.count() == 1
    # Original entry preserved.
    assert ledger.get_by_date("2026-01-01").source_id == "apollo-11-1969"


def test_non_idempotent_put_raises_on_duplicate(ledger):
    ledger.put(_entry("2026-01-01"))
    with pytest.raises(DuplicateDateError):
        ledger.put(_entry("2026-01-01"), idempotent=False)


def test_persistence_across_instances(tmp_path):
    path = str(tmp_path / "ledger.json")
    a = LocalLedger(path)
    a.put(_entry("2026-01-01"))
    b = LocalLedger(path)
    assert b.count() == 1
    assert b.get_by_date("2026-01-01") is not None


def test_coverage_counts_real_values():
    entries = [
        _entry("2026-01-01", era="1900s", theme="wonder"),
        _entry("2026-01-02", era="1900s", theme="loss"),
        _entry("2026-01-03", era="1800s", theme="wonder"),
    ]
    cov = compute_coverage(entries)
    assert cov["era"]["1900s"] == 2
    assert cov["era"]["1800s"] == 1
    assert cov["emotional_theme"]["wonder"] == 2
    assert cov["emotional_theme"]["loss"] == 1


def test_get_ledger_factory_local(tmp_path):
    path = str(tmp_path / "l.json")
    led = get_ledger(local_path=path)
    assert isinstance(led, LocalLedger)


def test_get_ledger_env_local(tmp_path, monkeypatch):
    path = str(tmp_path / "envledger.json")
    monkeypatch.setenv("LEDGER_LOCAL_PATH", path)
    led = get_ledger()
    assert isinstance(led, LocalLedger)
