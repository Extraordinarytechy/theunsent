"""Tests for the curated source dataset and its loader."""

from agent.dataset import load_sources
from agent.models import SourceEvent


def test_dataset_loads_and_is_reasonably_sized():
    sources = load_sources()
    assert 40 <= len(sources) <= 80, "dataset should hold 40-60+ curated entries"
    assert all(isinstance(s, SourceEvent) for s in sources)


def test_dataset_ids_are_unique():
    sources = load_sources()
    ids = [s.id for s in sources]
    assert len(set(ids)) == len(ids)


def test_every_source_has_required_content():
    sources = load_sources()
    for s in sources:
        assert s.id
        assert s.title
        assert s.era
        assert s.geography
        assert s.factual_summary, f"{s.id} missing factual_summary"
        # Enough creative options to enumerate candidate perspectives.
        assert s.people_roles, f"{s.id} has no roles"
        assert s.possible_themes, f"{s.id} has no themes"
        assert s.possible_perspectives, f"{s.id} has no perspectives"


def test_source_roundtrips_through_dict():
    sources = load_sources()
    s = sources[0]
    assert SourceEvent.from_dict(s.to_dict()) == s
