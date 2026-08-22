"""End-to-end tests for the orchestrator: idempotency, retry, failure, memory."""

import pytest

from agent.app import run_agent
from agent.dataset import load_sources
from agent.memory import LocalLedger
from agent.publisher import LocalPublisher
from agent.generator import MockGenerator, MalformedResponseError


@pytest.fixture
def sources():
    return load_sources()


@pytest.fixture
def ledger(tmp_path):
    return LocalLedger(str(tmp_path / "ledger.json"))


@pytest.fixture
def publisher(tmp_path):
    return LocalPublisher(str(tmp_path / "web"))


def _run(date, sources, ledger, publisher, generator=None):
    return run_agent(
        generation_date=date,
        sources=sources,
        ledger=ledger,
        publisher=publisher,
        generator=generator or MockGenerator(),
    )


# --------------------------------------------------------------------------
# Happy path + publishing
# --------------------------------------------------------------------------

def test_successful_run_publishes_everything(sources, ledger, publisher):
    res = _run("2026-08-22", sources, ledger, publisher)
    assert res.status == "published"
    assert res.artifact["title"]
    # Ledger updated.
    assert ledger.count() == 1
    # Artifact + latest + index written.
    assert publisher.get_artifact("2026-08-22") is not None
    assert publisher._read("latest.json")["generation_date"] == "2026-08-22"
    idx = publisher._read("index.json")
    assert idx["count"] == 1
    assert idx["last_run"]["status"] == "completed"
    assert idx["last_run"]["output"] == "Published"


def test_artifact_contains_all_required_sections(sources, ledger, publisher):
    res = _run("2026-08-22", sources, ledger, publisher)
    a = res.artifact
    for key in ["title", "letter", "missing_reply", "real_story", "agent_note",
                "perspective", "novelty_score", "novelty_signal", "memory_delta",
                "content_label", "quality"]:
        assert key in a
    # Fictional/factual separation is explicit.
    assert "Fictional" in a["content_label"]


# --------------------------------------------------------------------------
# Idempotency
# --------------------------------------------------------------------------

def test_second_run_same_day_is_idempotent(sources, ledger, publisher):
    first = _run("2026-08-22", sources, ledger, publisher)
    second = _run("2026-08-22", sources, ledger, publisher)
    assert first.status == "published"
    assert second.status == "idempotent"
    # No duplicate ledger entry.
    assert ledger.count() == 1
    # Same artifact returned.
    assert second.artifact["title"] == first.artifact["title"]


def test_idempotent_run_does_not_call_generator(sources, ledger, publisher):
    _run("2026-08-22", sources, ledger, publisher)

    class _ExplodingGenerator:
        def generate(self, *a, **k):
            raise AssertionError("generator must not be called on idempotent run")

    res = run_agent(
        generation_date="2026-08-22",
        sources=sources, ledger=ledger, publisher=publisher,
        generator=_ExplodingGenerator(),
    )
    assert res.status == "idempotent"


# --------------------------------------------------------------------------
# The critical "second run remembers the first" demonstration
# --------------------------------------------------------------------------

def test_second_day_selects_a_different_perspective(sources, ledger, publisher):
    day1 = _run("2026-08-22", sources, ledger, publisher)
    day2 = _run("2026-08-23", sources, ledger, publisher)
    p1 = day1.artifact["perspective"]
    p2 = day2.artifact["perspective"]
    # The agent remembered day 1 and deliberately diverged.
    assert p2["source_id"] != p1["source_id"]
    assert day2.novelty_score > 0.0


def test_many_days_build_a_varied_archive(sources, ledger, publisher):
    used = []
    for i in range(6):
        res = _run(f"2026-09-0{i+1}", sources, ledger, publisher)
        used.append(res.artifact["perspective"]["source_id"])
    assert ledger.count() == 6
    assert len(set(used)) >= 5  # healthy variety


# --------------------------------------------------------------------------
# Retry with corrective feedback
# --------------------------------------------------------------------------

class _RetryThenSucceedGenerator:
    """Fails validation on the first attempt, succeeds once corrected."""

    def __init__(self):
        self.calls = 0

    def generate(self, source, perspective, correction=None):
        self.calls += 1
        good = MockGenerator().generate(source, perspective)
        if self.calls == 1:
            good["letter"] = "Too short."  # will fail creative_quality
        return good


def test_retry_recovers_from_a_bad_first_attempt(sources, ledger, publisher):
    gen = _RetryThenSucceedGenerator()
    res = _run("2026-08-22", sources, ledger, publisher, generator=gen)
    assert res.status == "published"
    assert gen.calls == 2          # one retry happened
    assert res.attempts == 2
    assert ledger.count() == 1


class _MalformedThenSucceedGenerator:
    """Raises a malformed-response error first, then succeeds."""

    def __init__(self):
        self.calls = 0

    def generate(self, source, perspective, correction=None):
        self.calls += 1
        if self.calls == 1:
            raise MalformedResponseError("no json")
        return MockGenerator().generate(source, perspective)


def test_retry_recovers_from_malformed_response(sources, ledger, publisher):
    gen = _MalformedThenSucceedGenerator()
    res = _run("2026-08-22", sources, ledger, publisher, generator=gen)
    assert res.status == "published"
    assert gen.calls == 2


# --------------------------------------------------------------------------
# Quality failure must NOT corrupt the archive
# --------------------------------------------------------------------------

class _AlwaysBadGenerator:
    def generate(self, source, perspective, correction=None):
        good = MockGenerator().generate(source, perspective)
        good["letter"] = "Nope."           # always too short
        good["missing_reply"] = "Nope."    # identical + too short
        return good


def test_persistent_quality_failure_publishes_nothing(sources, ledger, publisher):
    res = _run("2026-08-22", sources, ledger, publisher, generator=_AlwaysBadGenerator())
    assert res.status == "failed_quality"
    # Archive untouched.
    assert ledger.count() == 0
    assert publisher.get_artifact("2026-08-22") is None


def test_failed_run_can_be_retried_next_time(sources, ledger, publisher):
    # A bad run fails and reserves nothing...
    bad = _run("2026-08-22", sources, ledger, publisher, generator=_AlwaysBadGenerator())
    assert bad.status == "failed_quality"
    # ...so the same date can still succeed on a later invocation.
    good = _run("2026-08-22", sources, ledger, publisher)
    assert good.status == "published"
    assert ledger.count() == 1


class _MalformedForeverGenerator:
    def generate(self, source, perspective, correction=None):
        raise MalformedResponseError("never valid")


def test_unparseable_generation_fails_safely(sources, ledger, publisher):
    res = _run("2026-08-22", sources, ledger, publisher,
               generator=_MalformedForeverGenerator())
    assert res.status == "failed_quality"
    assert ledger.count() == 0
