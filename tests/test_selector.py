"""Tests for novelty scoring and perspective selection."""

import pytest

from agent.dataset import load_sources
from agent.models import Perspective, LedgerEntry
from agent.selector import (
    compute_novelty,
    novelty_signal,
    select_perspective,
    _dimension_similarity,
    DEFAULT_DECAY,
)


def _perspective(**overrides) -> Perspective:
    base = dict(
        source_id="apollo-11-1969",
        era="1900s",
        geography="Outer Space",
        role="astronaut",
        relationship="to a sibling on Earth",
        emotional_theme="wonder",
        narrative_perspective="explorer",
        letter_type="to the future",
    )
    base.update(overrides)
    return Perspective(**base)


def _ledger_from(p: Perspective, date="2026-01-01") -> LedgerEntry:
    dm = p.to_dimension_map()
    return LedgerEntry(
        artifact_id="a-" + date,
        generation_date=date,
        subject_id=p.source_id,
        subject=p.source_id,
        era=dm["era"],
        geography=dm["geography"],
        role=dm["role"],
        relationship=dm["relationship"],
        emotional_theme=dm["emotional_theme"],
        narrative_perspective=dm["narrative_perspective"],
        letter_type=dm["letter_type"],
        novelty_score=1.0,
        title="t",
        status="published",
        source_id=p.source_id,
    )


# --------------------------------------------------------------------------
# Dimension similarity
# --------------------------------------------------------------------------

def test_similarity_zero_with_empty_history():
    assert _dimension_similarity("wonder", [], DEFAULT_DECAY) == 0.0


def test_similarity_full_for_most_recent_match():
    # A match at rank 0 contributes decay**0 == 1.0
    assert _dimension_similarity("wonder", ["wonder"], DEFAULT_DECAY) == 1.0


def test_similarity_decays_with_distance():
    recent = _dimension_similarity("wonder", ["loss", "wonder"], DEFAULT_DECAY)
    older = _dimension_similarity("wonder", ["loss", "loss", "wonder"], DEFAULT_DECAY)
    assert recent > older > 0.0


def test_similarity_is_capped_at_one():
    vals = ["wonder"] * 10
    assert _dimension_similarity("wonder", vals, DEFAULT_DECAY) == 1.0


# --------------------------------------------------------------------------
# Novelty scoring
# --------------------------------------------------------------------------

def test_empty_history_is_maximally_novel():
    result = compute_novelty(_perspective(), history=[])
    assert result.score == 1.0
    assert all(v == 1.0 for v in result.breakdown.values())


def test_exact_repeat_scores_low():
    p = _perspective()
    history = [_ledger_from(p)]
    result = compute_novelty(p, history)
    # Every dimension matched the single most-recent entry -> novelty 0.
    assert result.score == 0.0


def test_partial_change_scores_between():
    p = _perspective()
    history = [_ledger_from(p)]
    # Change only the theme; other dimensions still repeat.
    candidate = _perspective(emotional_theme="grief")
    result = compute_novelty(candidate, history)
    assert 0.0 < result.score < 1.0
    assert result.breakdown["emotional_theme"] == 1.0
    assert result.breakdown["role"] == 0.0


def test_changing_high_weight_dimension_raises_score_more():
    p = _perspective()
    history = [_ledger_from(p)]
    change_narrative = compute_novelty(
        _perspective(narrative_perspective="child"), history
    ).score
    change_geo = compute_novelty(_perspective(geography="Europe"), history).score
    # narrative_perspective is weighted higher than geography.
    assert change_narrative > change_geo


def test_recent_repeat_penalized_more_than_old():
    p = _perspective()
    # Build history where the same perspective appears, plus filler entries.
    filler = _ledger_from(_perspective(source_id="voyager-golden-record-1977",
                                       era="1900s", role="scientist",
                                       relationship="to an unknown finder",
                                       emotional_theme="hope",
                                       narrative_perspective="creator",
                                       letter_type="to a stranger"), "2026-02-01")
    recent_hist = [_ledger_from(p, "2026-03-01"), filler]
    old_hist = [filler, _ledger_from(p, "2026-01-01")]
    recent_score = compute_novelty(p, recent_hist).score
    old_score = compute_novelty(p, old_hist).score
    assert old_score > recent_score


# --------------------------------------------------------------------------
# Novelty signal labels
# --------------------------------------------------------------------------

def test_novelty_signal_thresholds():
    assert novelty_signal(0.99) == "Previously unexplored"
    assert novelty_signal(0.88) == "New perspective"
    assert novelty_signal(0.75) == "Rare combination"
    assert novelty_signal(0.55) == "Fresh angle"
    assert novelty_signal(0.2) == "Revisited territory"


def test_unexplored_relationship_signal():
    signal = novelty_signal(0.85, {"relationship": 1.0})
    assert signal == "Previously unexplored relationship"


# --------------------------------------------------------------------------
# Selection
# --------------------------------------------------------------------------

def test_select_from_empty_history_returns_valid_selection():
    sources = load_sources()
    sel = select_perspective(sources, history=[], seed="2026-08-22")
    assert sel.perspective.source_id in {s.id for s in sources}
    assert sel.source.id == sel.perspective.source_id
    assert 0.0 <= sel.novelty.score <= 1.0


def test_selection_is_deterministic_for_same_seed():
    sources = load_sources()
    a = select_perspective(sources, history=[], seed="2026-08-22")
    b = select_perspective(sources, history=[], seed="2026-08-22")
    assert a.perspective.to_dimension_map() == b.perspective.to_dimension_map()


def test_selection_varies_with_seed():
    sources = load_sources()
    seeds = ["2026-08-22", "2026-08-23", "2026-08-24", "2026-08-25", "2026-08-26"]
    chosen = {
        tuple(select_perspective(sources, history=[], seed=s)
              .perspective.to_dimension_map().values())
        for s in seeds
    }
    # Different seeds should not all collapse to a single perspective.
    assert len(chosen) > 1


def test_selection_avoids_recent_source():
    """After 'using' a source, selection should prefer a different source."""
    sources = load_sources()
    first = select_perspective(sources, history=[], seed="2026-08-22")
    history = [_ledger_from(first.perspective, "2026-08-22")]
    second = select_perspective(sources, history=history, seed="2026-08-23")
    assert second.perspective.source_id != first.perspective.source_id


def test_selection_diverges_over_a_run_of_days():
    """Simulate several autonomous days; the archive should stay varied."""
    sources = load_sources()
    history: list[LedgerEntry] = []
    used_sources: list[str] = []
    for i in range(8):
        seed = f"2026-09-0{i+1}"
        sel = select_perspective(sources, history=history, seed=seed)
        used_sources.append(sel.perspective.source_id)
        history.insert(0, _ledger_from(sel.perspective, seed))
    # Over 8 days we expect a healthy spread of distinct sources.
    assert len(set(used_sources)) >= 6


def test_select_with_no_sources_raises():
    with pytest.raises(ValueError):
        select_perspective([], history=[], seed="x")
