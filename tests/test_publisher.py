"""Tests for the publishing layer (LocalPublisher + index building)."""

from agent.publisher import LocalPublisher, build_index, get_publisher
from agent.models import Artifact, LedgerEntry


def _artifact(date="2026-01-01"):
    return Artifact(
        artifact_id="unsent-" + date,
        generation_date=date,
        title="The Letter the Moon Never Received",
        letter="A long letter body.",
        missing_reply="A distinct reply.",
        real_story="Facts.",
        agent_note="Why this perspective.",
        theme="wonder",
        emotional_arc=["a", "b"],
        creative_reasoning_summary="summary",
        perspective={
            "source_id": "apollo-11-1969", "era": "1900s",
            "geography": "Outer Space", "role": "astronaut",
            "relationship": "to a sibling", "emotional_theme": "wonder",
            "narrative_perspective": "explorer", "letter_type": "to the future",
        },
        novelty_score=0.92,
        novelty_signal="New perspective",
        memory_delta="Added: 1900s / astronaut / to a sibling / wonder",
        source_reference="NASA",
        content_label="Fictional correspondence based on a real event",
    )


def _entry(date, era="1900s", theme="wonder"):
    return LedgerEntry(
        artifact_id="unsent-" + date, generation_date=date,
        subject_id="apollo-11-1969", subject="Apollo 11", era=era,
        geography="Outer Space", role="astronaut", relationship="to a sibling",
        emotional_theme=theme, narrative_perspective="explorer",
        letter_type="to the future", novelty_score=0.9, title="t",
        status="published", source_id="apollo-11-1969",
    )


def test_put_and_get_artifact(tmp_path):
    pub = LocalPublisher(str(tmp_path))
    art = _artifact("2026-02-02")
    pub.put_artifact(art)
    got = pub.get_artifact("2026-02-02")
    assert got["title"] == art.title
    # latest.json mirrors the newest artifact.
    latest = pub._read("latest.json")
    assert latest["generation_date"] == "2026-02-02"


def test_get_missing_artifact_returns_none(tmp_path):
    pub = LocalPublisher(str(tmp_path))
    assert pub.get_artifact("1999-01-01") is None


def test_build_index_has_real_counts_and_coverage():
    entries = [_entry("2026-01-02", theme="wonder"),
               _entry("2026-01-01", theme="loss")]
    idx = build_index(entries, last_run={"status": "completed"})
    assert idx["count"] == 2
    assert idx["coverage"]["emotional_theme"]["wonder"] == 1
    assert idx["coverage"]["emotional_theme"]["loss"] == 1
    assert idx["last_run"]["status"] == "completed"
    assert len(idx["artifacts"]) == 2


def test_put_index_writes_index_and_activity(tmp_path):
    pub = LocalPublisher(str(tmp_path))
    idx = build_index([_entry("2026-01-01")], last_run={"status": "completed"})
    pub.put_index(idx)
    assert pub._read("index.json")["count"] == 1
    assert pub._read("activity.json")["status"] == "completed"


def test_get_publisher_factory_local(tmp_path):
    pub = get_publisher(local_dir=str(tmp_path))
    assert isinstance(pub, LocalPublisher)
