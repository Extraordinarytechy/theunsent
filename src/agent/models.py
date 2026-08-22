"""
THE UNSENT - Core data models.

These dataclasses define the stable schemas that flow through the entire
autonomous pipeline: source events -> selected perspective -> generated
artifact -> ledger entry.

Design principles:
- Pure Python, no AWS dependencies (so they can be unit tested in isolation).
- Every model can round-trip to/from plain dicts (for DynamoDB / S3 / JSON).
- Fields are explicit; we never rely on the LLM to invent structural keys.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import List, Optional, Dict, Any


# ---------------------------------------------------------------------------
# Controlled vocabularies
#
# The agent's novelty logic operates over a set of DIMENSIONS. Keeping the
# canonical dimension names in one place avoids typos leaking across modules.
# ---------------------------------------------------------------------------

# The dimensions that define a "perspective". Novelty is measured across these.
PERSPECTIVE_DIMENSIONS: List[str] = [
    "source_id",           # which historical source event
    "era",                 # e.g. "1900s", "1700s"
    "geography",           # broad region, e.g. "North America"
    "role",                # occupation/role of the letter's author
    "relationship",        # author -> recipient relationship
    "emotional_theme",     # dominant feeling
    "narrative_perspective",  # e.g. "witness", "creator", "child"
    "letter_type",         # creative format/direction of the letter
]

# Suggested value sets (used for validation hints and UI facets). The dataset
# may extend these; these are the "known good" defaults.
KNOWN_ERAS = ["ancient", "1600s", "1700s", "1800s", "1900s", "2000s", "future"]
KNOWN_THEMES = [
    "wonder", "loss", "hope", "fear", "curiosity", "regret",
    "gratitude", "longing", "pride", "defiance", "grief", "awe",
]
KNOWN_PERSPECTIVES = [
    "creator", "witness", "child", "explorer", "engineer", "worker",
    "sibling", "stranger", "parent", "survivor", "keeper", "dreamer",
]
KNOWN_LETTER_TYPES = [
    "to the future", "to the departed", "to the unborn", "to a stranger",
    "to the invention", "to the self", "to the lost", "to the machine",
    "to the recipient who never received it",
]


# ---------------------------------------------------------------------------
# Source dataset model
# ---------------------------------------------------------------------------

@dataclass
class SourceEvent:
    """A single curated, factual historical/scientific/cultural anchor.

    The letter is *creative*; this record supplies the *facts*. The generator
    is permitted to interpret the event imaginatively but must not contradict
    or fabricate beyond `factual_summary`.
    """

    id: str
    title: str
    period: str                     # human-readable, e.g. "1969" or "1600s"
    era: str                        # normalized bucket, e.g. "1900s"
    location: str                   # human-readable place
    geography: str                  # normalized region for novelty scoring
    category: str                   # science, exploration, invention, ...
    factual_summary: str            # conservative, verifiable facts only
    people_roles: List[str] = field(default_factory=list)
    source_reference: str = ""      # where the fact came from
    possible_themes: List[str] = field(default_factory=list)
    possible_perspectives: List[str] = field(default_factory=list)
    possible_relationships: List[str] = field(default_factory=list)
    possible_letter_types: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "SourceEvent":
        return SourceEvent(
            id=d["id"],
            title=d["title"],
            period=d.get("period", ""),
            era=d["era"],
            location=d.get("location", ""),
            geography=d["geography"],
            category=d.get("category", ""),
            factual_summary=d.get("factual_summary", ""),
            people_roles=list(d.get("people_roles", [])),
            source_reference=d.get("source_reference", ""),
            possible_themes=list(d.get("possible_themes", [])),
            possible_perspectives=list(d.get("possible_perspectives", [])),
            possible_relationships=list(d.get("possible_relationships", [])),
            possible_letter_types=list(d.get("possible_letter_types", [])),
        )


# ---------------------------------------------------------------------------
# Perspective (the agent's creative decision)
# ---------------------------------------------------------------------------

@dataclass
class Perspective:
    """A concrete combination of dimensions selected for one artifact.

    This is what the selector produces and what novelty is scored against.
    """

    source_id: str
    era: str
    geography: str
    role: str
    relationship: str
    emotional_theme: str
    narrative_perspective: str
    letter_type: str

    def to_dimension_map(self) -> Dict[str, str]:
        """Return {dimension_name: value} limited to PERSPECTIVE_DIMENSIONS."""
        return {
            "source_id": self.source_id,
            "era": self.era,
            "geography": self.geography,
            "role": self.role,
            "relationship": self.relationship,
            "emotional_theme": self.emotional_theme,
            "narrative_perspective": self.narrative_perspective,
            "letter_type": self.letter_type,
        }

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "Perspective":
        return Perspective(
            source_id=d["source_id"],
            era=d["era"],
            geography=d["geography"],
            role=d["role"],
            relationship=d["relationship"],
            emotional_theme=d["emotional_theme"],
            narrative_perspective=d["narrative_perspective"],
            letter_type=d["letter_type"],
        )


# ---------------------------------------------------------------------------
# Humanity Ledger entry (persistent memory)
# ---------------------------------------------------------------------------

@dataclass
class LedgerEntry:
    """One row in the Humanity Ledger (DynamoDB).

    Records what the agent has already explored so future runs can
    deliberately diverge.
    """

    artifact_id: str
    generation_date: str            # ISO date "YYYY-MM-DD"
    subject_id: str                 # == source_id
    subject: str                    # source title, for readability
    era: str
    geography: str
    role: str
    relationship: str
    emotional_theme: str
    narrative_perspective: str
    letter_type: str
    novelty_score: float
    title: str
    status: str                     # "published" | "failed"
    source_id: str
    created_at: str = ""            # ISO timestamp of run

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "LedgerEntry":
        return LedgerEntry(
            artifact_id=d["artifact_id"],
            generation_date=d["generation_date"],
            subject_id=d.get("subject_id", d.get("source_id", "")),
            subject=d.get("subject", ""),
            era=d.get("era", ""),
            geography=d.get("geography", ""),
            role=d.get("role", ""),
            relationship=d.get("relationship", ""),
            emotional_theme=d.get("emotional_theme", ""),
            narrative_perspective=d.get("narrative_perspective", ""),
            letter_type=d.get("letter_type", ""),
            novelty_score=float(d.get("novelty_score", 0.0)),
            title=d.get("title", ""),
            status=d.get("status", "published"),
            source_id=d.get("source_id", d.get("subject_id", "")),
            created_at=d.get("created_at", ""),
        )

    def to_perspective(self) -> Perspective:
        return Perspective(
            source_id=self.source_id,
            era=self.era,
            geography=self.geography,
            role=self.role,
            relationship=self.relationship,
            emotional_theme=self.emotional_theme,
            narrative_perspective=self.narrative_perspective,
            letter_type=self.letter_type,
        )


# ---------------------------------------------------------------------------
# Generated artifact (the daily creative output)
# ---------------------------------------------------------------------------

@dataclass
class Artifact:
    """The full published artifact, written to S3 as archive/<date>.json."""

    artifact_id: str
    generation_date: str
    title: str
    letter: str
    missing_reply: str
    real_story: str
    agent_note: str
    theme: str
    emotional_arc: List[str]
    creative_reasoning_summary: str

    # Structured perspective + provenance
    perspective: Dict[str, str]        # Perspective.to_dimension_map()
    novelty_score: float
    novelty_signal: str                # "New perspective" | "Rare combination" ...
    memory_delta: str                  # human-readable "Added: ..." line
    source_reference: str
    content_label: str                 # e.g. "Fictional correspondence"

    # Quality + run metadata
    quality: Dict[str, Any] = field(default_factory=dict)
    execution_id: str = ""
    status: str = "published"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @staticmethod
    def from_dict(d: Dict[str, Any]) -> "Artifact":
        return Artifact(
            artifact_id=d["artifact_id"],
            generation_date=d["generation_date"],
            title=d["title"],
            letter=d["letter"],
            missing_reply=d["missing_reply"],
            real_story=d["real_story"],
            agent_note=d.get("agent_note", ""),
            theme=d.get("theme", ""),
            emotional_arc=list(d.get("emotional_arc", [])),
            creative_reasoning_summary=d.get("creative_reasoning_summary", ""),
            perspective=dict(d.get("perspective", {})),
            novelty_score=float(d.get("novelty_score", 0.0)),
            novelty_signal=d.get("novelty_signal", ""),
            memory_delta=d.get("memory_delta", ""),
            source_reference=d.get("source_reference", ""),
            content_label=d.get("content_label", "Fictional correspondence"),
            quality=dict(d.get("quality", {})),
            execution_id=d.get("execution_id", ""),
            status=d.get("status", "published"),
        )
