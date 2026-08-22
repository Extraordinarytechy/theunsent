"""
THE UNSENT - Creative generation via Amazon Bedrock.

Given a factual SourceEvent and an application-selected Perspective, the
generator asks a Bedrock model (through the Converse API) to write the daily
artifact as STRUCTURED JSON. Application logic owns all metadata (perspective,
novelty); the model owns only the creative prose fields.

Design rules enforced here:
- The model ID is configurable via the BEDROCK_MODEL_ID environment variable.
  It is never hard-coded across the codebase.
- The Converse API is preferred (single interface across models).
- Output is requested as strict JSON and parsed defensively.
- The model may creatively interpret the event but must not fabricate facts
  in the "real_story"; that field must restate only the supplied summary.
- No hidden chain-of-thought is requested or exposed; only a concise agent note.

A MockGenerator is provided so the full pipeline (and demo mode) can run
without any AWS calls, and so unit tests never depend on live Bedrock.
"""

from __future__ import annotations

import json
import os
import re
from typing import Dict, List, Optional, Any

from .models import SourceEvent, Perspective


# Fields the model must return. Metadata (perspective/novelty) is NOT here;
# the application owns that.
REQUIRED_FIELDS = [
    "title",
    "letter",
    "missing_reply",
    "real_story",
    "agent_note",
    "theme",
    "emotional_arc",
    "creative_reasoning_summary",
    "quality_flags",
]

# Fallback only. The real model id is supplied via the BEDROCK_MODEL_ID
# environment variable (set by the SAM template); it is never hard-coded into
# the application flow.
DEFAULT_MODEL_ID = "global.amazon.nova-2-lite-v1:0"


class GenerationError(Exception):
    """Raised when generation cannot produce a usable result."""


class MalformedResponseError(GenerationError):
    """Raised when the model response cannot be parsed into the schema."""


# ---------------------------------------------------------------------------
# Prompt construction
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = (
    "You are the creative voice of THE UNSENT, an autonomous archive of "
    "letters that history never recorded. You give a voice to a perspective "
    "that was never written down.\n\n"
    "STRICT RULES:\n"
    "1. You write a fictional 'unsent letter' and a fictional 'missing reply'. "
    "These are imaginative reconstructions, never real historical documents.\n"
    "2. The 'real_story' field must contain ONLY facts drawn from the factual "
    "summary you are given. Do not add names, dates, numbers, or claims that "
    "are not in that summary. If unsure, stay general.\n"
    "3. Never present the fictional letter as a real quotation or real document.\n"
    "4. The missing reply must NOT merely restate or summarize the letter. It "
    "must add a genuinely new voice, viewpoint, or piece of the story.\n"
    "5. Stay consistent with the chosen era, place, role, and relationship.\n"
    "6. Do NOT include any hidden reasoning or chain-of-thought. The "
    "'agent_note' is a short, human-readable explanation only.\n"
    "7. Respond with a SINGLE valid JSON object and nothing else. No markdown "
    "fences, no commentary before or after."
)


def build_user_prompt(
    source: SourceEvent,
    perspective: Perspective,
    correction: Optional[str] = None,
) -> str:
    """Construct the user turn describing facts + the chosen creative angle."""
    dm = perspective.to_dimension_map()
    lines = [
        "Write today's artifact for THE UNSENT.",
        "",
        "FACTUAL SOURCE (the only facts you may state in real_story):",
        f"- Event: {source.title}",
        f"- When: {source.period}",
        f"- Where: {source.location}",
        f"- Summary: {source.factual_summary}",
        "",
        "CHOSEN CREATIVE PERSPECTIVE (already decided by the archive's memory):",
        f"- Era: {dm['era']}",
        f"- Region: {dm['geography']}",
        f"- Author's role: {dm['role']}",
        f"- Relationship (who the letter is addressed toward): {dm['relationship']}",
        f"- Dominant emotion: {dm['emotional_theme']}",
        f"- Narrative stance: {dm['narrative_perspective']}",
        f"- Letter direction / form: {dm['letter_type']}",
        "",
        "Write from this specific person's point of view. The letter should feel "
        "human, specific, and quietly moving - not a summary of events.",
        "",
        "Return JSON with EXACTLY these keys:",
        '{',
        '  "title": "a compelling, evocative title",',
        '  "letter": "the unsent letter (150-320 words)",',
        '  "missing_reply": "a hypothetical reply that adds a NEW voice (80-200 words)",',
        '  "real_story": "2-4 factual sentences using ONLY the summary above",',
        '  "agent_note": "1-2 sentences on why this perspective is worth voicing",',
        '  "theme": "one or two words for the core emotional theme",',
        '  "emotional_arc": ["3-5", "short", "emotional", "beats"],',
        '  "creative_reasoning_summary": "1 sentence, no chain-of-thought",',
        '  "quality_flags": []',
        '}',
    ]
    if correction:
        lines += [
            "",
            "IMPORTANT - your previous attempt was rejected. Fix these issues:",
            correction,
        ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Robust JSON extraction
# ---------------------------------------------------------------------------

def extract_json(text: str) -> Dict[str, Any]:
    """Parse the first well-formed JSON object out of a model response."""
    if not text or not text.strip():
        raise MalformedResponseError("Empty model response.")

    # Fast path: the whole thing is JSON.
    stripped = text.strip()
    # Strip markdown fences if present.
    fenced = re.match(r"^```(?:json)?\s*(.*?)\s*```$", stripped, re.DOTALL)
    if fenced:
        stripped = fenced.group(1).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        pass

    # Fallback: find the first balanced { ... } block.
    start = stripped.find("{")
    if start == -1:
        raise MalformedResponseError("No JSON object found in response.")
    depth = 0
    in_str = False
    escape = False
    for i in range(start, len(stripped)):
        ch = stripped[i]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    candidate = stripped[start : i + 1]
                    try:
                        return json.loads(candidate)
                    except json.JSONDecodeError as exc:
                        raise MalformedResponseError(
                            f"Malformed JSON object: {exc}"
                        ) from exc
    raise MalformedResponseError("Unbalanced JSON braces in response.")


def validate_shape(data: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure all required creative fields are present and well-typed."""
    if not isinstance(data, dict):
        raise MalformedResponseError("Model response is not a JSON object.")

    missing = [f for f in REQUIRED_FIELDS if f not in data]
    if missing:
        raise MalformedResponseError(f"Missing fields: {missing}")

    for f in ["title", "letter", "missing_reply", "real_story", "agent_note", "theme"]:
        if not isinstance(data[f], str) or not data[f].strip():
            raise MalformedResponseError(f"Field '{f}' must be a non-empty string.")

    if not isinstance(data["emotional_arc"], list) or not data["emotional_arc"]:
        raise MalformedResponseError("Field 'emotional_arc' must be a non-empty list.")
    data["emotional_arc"] = [str(x) for x in data["emotional_arc"]]

    if not isinstance(data.get("quality_flags", []), list):
        raise MalformedResponseError("Field 'quality_flags' must be a list.")

    return data


def apply_field_defaults(
    data: Dict[str, Any],
    source: SourceEvent,
    perspective: Perspective,
) -> Dict[str, Any]:
    """Fill derivable / non-essential fields when a model omits or blanks them.

    Some models (e.g. compact ones) reliably return the creative core but leave
    secondary fields empty. Rather than discarding otherwise-good output, we
    supply safe, non-fabricating defaults for fields we can derive ourselves:

    - real_story  -> the curated factual summary (never invents facts)
    - theme       -> the already-selected perspective emotion
    - agent_note, emotional_arc, creative_reasoning_summary, quality_flags

    The genuinely creative fields (title, letter, missing_reply) are NOT
    defaulted here; if a model fails to produce those, that is a real quality
    failure and the normal retry/self-critique path must handle it.
    """
    if not isinstance(data, dict):
        return data

    dm = perspective.to_dimension_map()

    def _blank(key: str) -> bool:
        # Treat anything that is not a non-empty string as needing a default.
        # This covers None, "", whitespace, and non-string types (list/dict/
        # number) that some models emit for these secondary fields.
        v = data.get(key)
        return not (isinstance(v, str) and v.strip())

    if _blank("real_story"):
        data["real_story"] = source.factual_summary
    if _blank("theme"):
        data["theme"] = dm["emotional_theme"]
    if _blank("agent_note"):
        data["agent_note"] = (
            f"The archive gave voice to a {dm['role']} speaking "
            f"{dm['relationship']}."
        )
    if _blank("creative_reasoning_summary"):
        data["creative_reasoning_summary"] = (
            f"Framed {source.title} through a {dm['role']}'s {dm['emotional_theme']}."
        )
    arc = data.get("emotional_arc")
    if not isinstance(arc, list) or not arc:
        data["emotional_arc"] = [dm["emotional_theme"]]
    if not isinstance(data.get("quality_flags"), list):
        data["quality_flags"] = []

    return data


# ---------------------------------------------------------------------------
# Bedrock generator (production)
# ---------------------------------------------------------------------------

class BedrockGenerator:
    """Generates artifacts using the Amazon Bedrock Converse API."""

    def __init__(
        self,
        model_id: Optional[str] = None,
        client=None,
        region: Optional[str] = None,
        max_tokens: int = 1600,
        temperature: float = 0.8,
        top_p: float = 0.9,
    ):
        self.model_id = model_id or os.environ.get("BEDROCK_MODEL_ID", DEFAULT_MODEL_ID)
        self.max_tokens = int(os.environ.get("BEDROCK_MAX_TOKENS", max_tokens))
        self.temperature = float(os.environ.get("BEDROCK_TEMPERATURE", temperature))
        self.top_p = top_p
        if client is not None:
            self.client = client
        else:
            import boto3  # lazy import

            self.client = boto3.client(
                "bedrock-runtime",
                region_name=region or os.environ.get("AWS_REGION"),
            )

    def _invoke(self, user_prompt: str) -> str:
        response = self.client.converse(
            modelId=self.model_id,
            messages=[{"role": "user", "content": [{"text": user_prompt}]}],
            system=[{"text": SYSTEM_PROMPT}],
            inferenceConfig={
                "maxTokens": self.max_tokens,
                "temperature": self.temperature,
                "topP": self.top_p,
            },
        )
        try:
            content: List[dict] = response["output"]["message"]["content"]
            for part in content:
                if "text" in part:
                    return part["text"]
        except (KeyError, TypeError) as exc:
            raise MalformedResponseError(f"Unexpected Converse response: {exc}") from exc
        raise MalformedResponseError("No text content in Converse response.")

    def generate(
        self,
        source: SourceEvent,
        perspective: Perspective,
        correction: Optional[str] = None,
    ) -> Dict[str, Any]:
        prompt = build_user_prompt(source, perspective, correction)
        raw = self._invoke(prompt)
        try:
            data = extract_json(raw)
            data = apply_field_defaults(data, source, perspective)
            return validate_shape(data)
        except MalformedResponseError as exc:
            # Enrich the error with a bounded preview of the raw model output so
            # CloudWatch shows exactly what the model returned when it doesn't
            # conform, without exposing anything sensitive (it is the model's
            # own creative text).
            preview = (raw or "")[:400].replace("\n", " ")
            raise MalformedResponseError(f"{exc} | raw_preview={preview!r}") from exc


# ---------------------------------------------------------------------------
# Mock generator (demo / tests) - deterministic, no AWS
# ---------------------------------------------------------------------------

class MockGenerator:
    """Deterministic offline generator that produces schema-valid artifacts.

    Used by demo mode (when USE_MOCK_BEDROCK=1) and by the unit tests. It does
    not call any AWS service and never fabricates facts: real_story is derived
    directly from the source summary.
    """

    def generate(
        self,
        source: SourceEvent,
        perspective: Perspective,
        correction: Optional[str] = None,
    ) -> Dict[str, Any]:
        dm = perspective.to_dimension_map()
        role = dm["role"]
        rel = dm["relationship"]
        theme = dm["emotional_theme"]

        # Lowercase a leading article so titles read grammatically.
        subj = source.title
        subj_lower = subj
        for art in ("The ", "An ", "A "):
            if subj.startswith(art):
                subj_lower = art.lower() + subj[len(art):]
                break

        # Deterministic title variety keyed on the source id.
        title_variants = [
            f"The Letter {subj_lower} Never Received",
            f"What I Could Not Send from {source.location.split(',')[0]}",
            f"To Whoever Finds This",
            f"A Letter Toward {rel.replace('to ', '').strip().capitalize()}",
        ]
        title = title_variants[sum(ord(c) for c in source.id) % len(title_variants)]

        letter = (
            f"I do not know if these words will ever reach you. I am {role}, and "
            f"I write this {rel}. Around me, {source.title.lower()} is unfolding, "
            f"and I feel certain it will outlast me and everyone I know. There is "
            f"so much {theme} in this single hour that I can barely hold the pen "
            f"steady against the page. The others do not speak of it, but I can "
            f"see it in how they pause, how they look toward the horizon a moment "
            f"too long. I keep thinking of you, though we have never met and may "
            f"never meet. If you are reading this, then something of me survived "
            f"the distance between us. Know that I was here, that I noticed the "
            f"weight of it, and that I wanted someone, somewhere, to remember. "
            f"Perhaps you will understand what I could never bring myself to say "
            f"aloud, in a language the people around me would not have forgiven."
        )
        missing_reply = (
            f"Your letter found its way to me across a distance you could not have "
            f"measured. You wondered whether anyone would notice; I did. The world "
            f"you feared losing did change, but something of it survived in the "
            f"noticing itself. I am the proof that your {theme} was not wasted."
        )
        real_story = source.factual_summary

        return validate_shape(
            {
                "title": title,
                "letter": letter,
                "missing_reply": missing_reply,
                "real_story": real_story,
                "agent_note": (
                    f"The archive gave voice to a {role} speaking {rel}, a stance "
                    f"it had not recently explored."
                ),
                "theme": theme,
                "emotional_arc": ["uncertainty", theme, "reaching out", "quiet hope"],
                "creative_reasoning_summary": (
                    f"Framed {source.title} through a {role}'s {theme}."
                ),
                "quality_flags": [],
            }
        )


def get_generator(force_mock: Optional[bool] = None):
    """Factory: MockGenerator when USE_MOCK_BEDROCK is set, else Bedrock."""
    if force_mock is None:
        force_mock = os.environ.get("USE_MOCK_BEDROCK", "").lower() in ("1", "true", "yes")
    return MockGenerator() if force_mock else BedrockGenerator()
