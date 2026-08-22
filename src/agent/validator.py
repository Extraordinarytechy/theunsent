"""
THE UNSENT - Self-critique / quality validation.

Before an artifact is published, the agent critiques its own output against a
concrete rubric. We deliberately implement this as DETERMINISTIC application
logic rather than a second opaque LLM call: it is cheaper, reliable, fully
testable, and its verdicts are explainable.

The evaluation returns structured scores (0-10) plus a publish decision and a
list of human-readable issues. When it rejects an artifact, `correction_text()`
turns the issues into concrete feedback the generator can act on for a retry.

Rubric dimensions (per the product spec):
    factual_grounding      - real_story stays within the supplied facts
    originality            - novelty of the chosen perspective vs memory
    creative_quality       - the letter reads like a real, well-formed letter
    perspective_consistency- the output reflects the chosen role/era/theme
    reply_quality          - the missing reply adds a NEW voice, not a summary
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, List

from .models import SourceEvent, Perspective


# Default minimum score (per dimension) required to publish.
DEFAULT_MIN_SCORE = float(os.environ.get("QUALITY_MIN_SCORE", "6.0"))

# Acceptable length windows (word counts).
LETTER_MIN_WORDS = 90
LETTER_MAX_WORDS = 400
REPLY_MIN_WORDS = 40
REPLY_MAX_WORDS = 260

# If the reply shares more than this fraction of the letter's vocabulary, it is
# probably just restating it.
REPLY_MAX_JACCARD = 0.62

_WORD_RE = re.compile(r"[A-Za-z']+")
_NUM_RE = re.compile(r"\b\d{2,}\b")  # 2+ digit numbers (years, counts)

_STOPWORDS = {
    "the", "a", "an", "and", "or", "but", "if", "of", "to", "in", "on", "for",
    "with", "as", "at", "by", "from", "that", "this", "these", "those", "it",
    "is", "was", "were", "be", "been", "am", "are", "i", "you", "he", "she",
    "we", "they", "my", "your", "our", "their", "not", "no", "so", "will",
    "would", "could", "do", "did", "have", "has", "had", "me", "him", "her",
}


def _words(text: str) -> List[str]:
    return _WORD_RE.findall(text.lower())


def _content_words(text: str) -> set:
    return {w for w in _words(text) if w not in _STOPWORDS and len(w) > 2}


def _jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _clamp(x: float) -> float:
    return max(0.0, min(10.0, round(x, 2)))


@dataclass
class Evaluation:
    factual_grounding: float
    originality: float
    creative_quality: float
    perspective_consistency: float
    reply_quality: float
    publish: bool
    issues: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "factual_grounding": self.factual_grounding,
            "originality": self.originality,
            "creative_quality": self.creative_quality,
            "perspective_consistency": self.perspective_consistency,
            "reply_quality": self.reply_quality,
            "publish": self.publish,
            "issues": list(self.issues),
        }

    def correction_text(self) -> str:
        """Turn issues into concrete feedback for a regeneration attempt."""
        if not self.issues:
            return ""
        return "\n".join(f"- {issue}" for issue in self.issues)


# ---------------------------------------------------------------------------
# Individual checks
# ---------------------------------------------------------------------------

def _score_factual_grounding(real_story: str, source: SourceEvent, issues: List[str]) -> float:
    """real_story must not introduce numbers/years absent from the source facts."""
    source_text = f"{source.factual_summary} {source.period} {source.title} {source.location}"
    source_nums = set(_NUM_RE.findall(source_text))
    story_nums = set(_NUM_RE.findall(real_story))
    invented = story_nums - source_nums

    score = 10.0
    if invented:
        score -= 3.0 * len(invented)
        issues.append(
            "real_story introduces numbers/dates not in the source facts: "
            + ", ".join(sorted(invented))
            + ". Use only facts from the provided summary."
        )
    # A real_story that shares almost no vocabulary with the source is suspicious.
    overlap = _jaccard(_content_words(real_story), _content_words(source.factual_summary))
    if overlap < 0.12:
        score -= 3.0
        issues.append(
            "real_story does not appear grounded in the supplied facts; restate "
            "the actual event."
        )
    return _clamp(score)


def _score_originality(novelty_score: float) -> float:
    """Map the application-computed novelty [0,1] onto a 0-10 scale."""
    return _clamp(novelty_score * 10.0)


def _score_creative_quality(letter: str, issues: List[str]) -> float:
    n = len(_words(letter))
    score = 10.0
    if n < LETTER_MIN_WORDS:
        score -= 4.0
        issues.append(f"letter is too short ({n} words); aim for {LETTER_MIN_WORDS}-{LETTER_MAX_WORDS}.")
    elif n > LETTER_MAX_WORDS:
        score -= 2.0
        issues.append(f"letter is too long ({n} words); tighten toward {LETTER_MAX_WORDS} max.")

    # Discourage degenerate repetition (a low unique-word ratio).
    tokens = _words(letter)
    if tokens:
        unique_ratio = len(set(tokens)) / len(tokens)
        if unique_ratio < 0.4:
            score -= 3.0
            issues.append("letter is highly repetitive; vary the language.")

    # It should contain sentence structure.
    if letter.count(".") + letter.count("!") + letter.count("?") < 2:
        score -= 1.5
        issues.append("letter lacks sentence structure; write in full sentences.")
    return _clamp(score)


def _score_perspective_consistency(
    letter: str, theme_field: str, perspective: Perspective, issues: List[str]
) -> float:
    """Loose heuristic: the output should reflect the chosen theme/role."""
    score = 10.0
    text = letter.lower()
    chosen_theme = perspective.emotional_theme.lower()

    theme_ok = chosen_theme in text or chosen_theme in theme_field.lower()
    if not theme_ok:
        score -= 3.0
        issues.append(
            f"the chosen emotional theme '{perspective.emotional_theme}' is not "
            "evident; let it shape the tone."
        )
    return _clamp(score)


def _score_reply_quality(letter: str, reply: str, issues: List[str]) -> float:
    score = 10.0
    n = len(_words(reply))
    if n < REPLY_MIN_WORDS:
        score -= 4.0
        issues.append(f"missing_reply is too short ({n} words); aim for {REPLY_MIN_WORDS}-{REPLY_MAX_WORDS}.")
    elif n > REPLY_MAX_WORDS:
        score -= 2.0
        issues.append(f"missing_reply is too long ({n} words).")

    similarity = _jaccard(_content_words(letter), _content_words(reply))
    if similarity > REPLY_MAX_JACCARD:
        score -= 5.0
        issues.append(
            "missing_reply repeats too much of the letter; it must add a NEW "
            "voice and viewpoint rather than summarizing."
        )
    return _clamp(score)


# ---------------------------------------------------------------------------
# Top-level evaluation
# ---------------------------------------------------------------------------

def evaluate(
    fields: Dict[str, Any],
    source: SourceEvent,
    perspective: Perspective,
    novelty_score: float,
    min_score: float = DEFAULT_MIN_SCORE,
) -> Evaluation:
    """Critique a generated artifact. Returns structured scores + publish flag.

    `fields` is the validated creative dict from the generator.
    """
    issues: List[str] = []

    letter = fields.get("letter", "")
    reply = fields.get("missing_reply", "")
    real_story = fields.get("real_story", "")
    theme_field = fields.get("theme", "")

    factual = _score_factual_grounding(real_story, source, issues)
    originality = _score_originality(novelty_score)
    creative = _score_creative_quality(letter, issues)
    consistency = _score_perspective_consistency(letter, theme_field, perspective, issues)
    reply_quality = _score_reply_quality(letter, reply, issues)

    # Identical letter and reply is an automatic fail.
    if letter.strip() and letter.strip() == reply.strip():
        reply_quality = 0.0
        issues.append("missing_reply is identical to the letter.")

    scores = [factual, originality, creative, consistency, reply_quality]
    publish = all(s >= min_score for s in scores)

    return Evaluation(
        factual_grounding=factual,
        originality=originality,
        creative_quality=creative,
        perspective_consistency=consistency,
        reply_quality=reply_quality,
        publish=publish,
        issues=issues,
    )
