"""
THE UNSENT - Source selection and novelty scoring.

This module implements the *application-side* creative intelligence. We do not
ask the LLM to "be different"; instead we compute a deterministic novelty score
over the agent's memory (the Humanity Ledger) and select the most novel
perspective before any model is ever called.

Novelty model
-------------
A "perspective" is a combination of dimensions (see models.PERSPECTIVE_DIMENSIONS).
For each dimension we measure how *similar* a candidate value is to what the
agent has recently produced, using a recency-decayed match:

    similarity(dim) = min( sum over recent history of  decay ** rank , 1.0 )

where `rank` is 0 for the most recent artifact, 1 for the one before, etc.
A value used in the most recent artifact contributes 1.0 (fully similar);
a value used long ago contributes almost nothing.

    novelty(dim) = 1 - similarity(dim)

The overall novelty is a weighted average across dimensions, normalized to
[0.0, 1.0] where:

    0.0 = essentially a repeat of recent work
    1.0 = a completely fresh combination

Selection
---------
We enumerate valid candidate perspectives from the curated dataset, score every
one, and select the highest-scoring combination. Ties are broken deterministically
using a seed (typically the generation date) so the archive stays varied while
remaining fully reproducible.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple, Iterable

from .models import (
    SourceEvent,
    Perspective,
    LedgerEntry,
    PERSPECTIVE_DIMENSIONS,
    KNOWN_THEMES,
    KNOWN_PERSPECTIVES,
    KNOWN_LETTER_TYPES,
)


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

# Per-dimension weights. Dimensions that most define the "feel" of a letter
# (relationship, theme, narrative perspective) and the source itself are
# weighted higher so repeating them costs more novelty.
DEFAULT_WEIGHTS: Dict[str, float] = {
    "source_id": 1.5,
    "era": 1.0,
    "geography": 1.0,
    "role": 1.0,
    "relationship": 1.2,
    "emotional_theme": 1.2,
    "narrative_perspective": 1.3,
    "letter_type": 1.0,
}

# How quickly a past use "fades". 0.75 means the artifact before last counts
# 75% as much as the most recent one for similarity purposes.
DEFAULT_DECAY: float = 0.75

# Only the most recent N ledger entries influence novelty. Older work is
# considered fully "forgotten" for scoring (it may still be re-explored).
DEFAULT_WINDOW: int = 24

# Fallback vocabularies if a source under-specifies its options.
_FALLBACK_ROLES = ["witness", "keeper", "worker", "stranger"]
_FALLBACK_RELATIONSHIPS = [
    "to a stranger", "to the future", "to the departed", "to a child",
]


@dataclass
class NoveltyResult:
    """Score plus a per-dimension breakdown for transparency / UI."""
    score: float
    breakdown: Dict[str, float]

    def signal(self) -> str:
        return novelty_signal(self.score, self.breakdown)


# ---------------------------------------------------------------------------
# Core scoring
# ---------------------------------------------------------------------------

def _dimension_similarity(value: str, history_values: List[str], decay: float) -> float:
    """Recency-decayed similarity of `value` against history (most-recent-first)."""
    if not value:
        return 0.0
    sim = 0.0
    for rank, past in enumerate(history_values):
        if past == value:
            sim += decay ** rank
    return min(sim, 1.0)


def compute_novelty(
    candidate: Perspective,
    history: List[LedgerEntry],
    weights: Optional[Dict[str, float]] = None,
    decay: float = DEFAULT_DECAY,
    window: int = DEFAULT_WINDOW,
) -> NoveltyResult:
    """Compute the novelty of a candidate perspective against ledger history.

    `history` must be ordered most-recent-first.
    """
    weights = weights or DEFAULT_WEIGHTS
    recent = history[:window]

    # Pre-extract each dimension's history once.
    dim_history: Dict[str, List[str]] = {d: [] for d in PERSPECTIVE_DIMENSIONS}
    for entry in recent:
        dmap = entry.to_perspective().to_dimension_map()
        for d in PERSPECTIVE_DIMENSIONS:
            dim_history[d].append(dmap.get(d, ""))

    cand_map = candidate.to_dimension_map()
    total_w = 0.0
    weighted = 0.0
    breakdown: Dict[str, float] = {}

    for dim in PERSPECTIVE_DIMENSIONS:
        w = weights.get(dim, 1.0)
        sim = _dimension_similarity(cand_map.get(dim, ""), dim_history[dim], decay)
        nov = 1.0 - sim
        breakdown[dim] = round(nov, 4)
        weighted += w * nov
        total_w += w

    score = (weighted / total_w) if total_w else 1.0
    return NoveltyResult(score=round(score, 4), breakdown=breakdown)


def novelty_signal(score: float, breakdown: Optional[Dict[str, float]] = None) -> str:
    """Human-readable label for the UI / artifact."""
    breakdown = breakdown or {}
    # Highlight a fully-novel relationship when present, per the spec.
    if breakdown.get("relationship", 0.0) >= 0.999 and score >= 0.8:
        return "Previously unexplored relationship"
    if score >= 0.95:
        return "Previously unexplored"
    if score >= 0.85:
        return "New perspective"
    if score >= 0.70:
        return "Rare combination"
    if score >= 0.50:
        return "Fresh angle"
    return "Revisited territory"


# ---------------------------------------------------------------------------
# Candidate enumeration
# ---------------------------------------------------------------------------

def _options(values: Iterable[str], fallback: List[str]) -> List[str]:
    vals = [v for v in (values or []) if v]
    return vals if vals else list(fallback)


def _candidates_for_source(source: SourceEvent) -> List[Perspective]:
    """Enumerate the valid perspective combinations a single source supports."""
    roles = _options(source.people_roles, _FALLBACK_ROLES)
    relationships = _options(source.possible_relationships, _FALLBACK_RELATIONSHIPS)
    themes = _options(source.possible_themes, KNOWN_THEMES)
    narratives = _options(source.possible_perspectives, KNOWN_PERSPECTIVES)
    letter_types = _options(source.possible_letter_types, KNOWN_LETTER_TYPES)

    candidates: List[Perspective] = []
    for role in roles:
        for rel in relationships:
            for theme in themes:
                for narrative in narratives:
                    for lt in letter_types:
                        candidates.append(
                            Perspective(
                                source_id=source.id,
                                era=source.era,
                                geography=source.geography,
                                role=role,
                                relationship=rel,
                                emotional_theme=theme,
                                narrative_perspective=narrative,
                                letter_type=lt,
                            )
                        )
    return candidates


# ---------------------------------------------------------------------------
# Selection
# ---------------------------------------------------------------------------

@dataclass
class Selection:
    perspective: Perspective
    source: SourceEvent
    novelty: NoveltyResult


def _seed_rank(seed: str, perspective: Perspective) -> int:
    """Deterministic pseudo-random ordering key derived from a seed.

    Used only to break ties among equally-novel candidates so the archive
    varies day to day without ever being non-reproducible.
    """
    key = seed + "|" + "|".join(perspective.to_dimension_map().values())
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()
    return int(digest[:12], 16)


def select_perspective(
    sources: List[SourceEvent],
    history: List[LedgerEntry],
    weights: Optional[Dict[str, float]] = None,
    decay: float = DEFAULT_DECAY,
    window: int = DEFAULT_WINDOW,
    seed: str = "",
    epsilon: float = 1e-6,
) -> Selection:
    """Choose the most novel perspective across all sources.

    Args:
        sources: curated dataset.
        history: ledger entries, most-recent-first.
        seed: tie-break seed (typically the generation date string).
        epsilon: candidates within this distance of the max score are treated
                 as tied and resolved via the seed.

    Returns:
        The winning Selection (perspective + originating source + novelty).

    Raises:
        ValueError: if no sources / candidates are available.
    """
    if not sources:
        raise ValueError("No sources available for selection.")

    source_by_id = {s.id: s for s in sources}

    best_score = -1.0
    scored: List[Tuple[Perspective, NoveltyResult]] = []

    for source in sources:
        for cand in _candidates_for_source(source):
            result = compute_novelty(cand, history, weights, decay, window)
            scored.append((cand, result))
            if result.score > best_score:
                best_score = result.score

    if not scored:
        raise ValueError("No candidate perspectives could be generated.")

    # All candidates effectively tied with the best score.
    top = [(c, r) for (c, r) in scored if best_score - r.score <= epsilon]

    # Deterministic tie-break via seed.
    top.sort(key=lambda cr: _seed_rank(seed, cr[0]))
    chosen_perspective, chosen_result = top[0]

    return Selection(
        perspective=chosen_perspective,
        source=source_by_id[chosen_perspective.source_id],
        novelty=chosen_result,
    )
