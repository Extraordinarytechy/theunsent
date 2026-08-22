"""Tests for the generator: JSON extraction, shape validation, mock + Bedrock."""

import json
import pytest

from agent.dataset import load_sources
from agent.models import Perspective
from agent.generator import (
    MockGenerator,
    BedrockGenerator,
    extract_json,
    validate_shape,
    build_user_prompt,
    MalformedResponseError,
    REQUIRED_FIELDS,
    DEFAULT_MODEL_ID,
)


def _source():
    return load_sources()[0]


def _perspective():
    s = _source()
    return Perspective(
        source_id=s.id,
        era=s.era,
        geography=s.geography,
        role="astronaut",
        relationship="to a sibling on Earth",
        emotional_theme="wonder",
        narrative_perspective="explorer",
        letter_type="to the future",
    )


# --------------------------------------------------------------------------
# JSON extraction
# --------------------------------------------------------------------------

def test_extract_plain_json():
    data = extract_json('{"a": 1, "b": "x"}')
    assert data == {"a": 1, "b": "x"}


def test_extract_json_with_markdown_fence():
    text = '```json\n{"a": 1}\n```'
    assert extract_json(text) == {"a": 1}


def test_extract_json_with_surrounding_prose():
    text = 'Here is the artifact:\n{"a": 1, "nested": {"b": 2}}\nThanks!'
    assert extract_json(text) == {"a": 1, "nested": {"b": 2}}


def test_extract_json_handles_braces_in_strings():
    text = '{"letter": "a } inside a string", "n": 1}'
    assert extract_json(text) == {"letter": "a } inside a string", "n": 1}


def test_extract_empty_raises():
    with pytest.raises(MalformedResponseError):
        extract_json("   ")


def test_extract_no_json_raises():
    with pytest.raises(MalformedResponseError):
        extract_json("no json here at all")


def test_extract_malformed_raises():
    with pytest.raises(MalformedResponseError):
        extract_json('{"a": 1, "b": }')


# --------------------------------------------------------------------------
# Shape validation
# --------------------------------------------------------------------------

def _valid_fields():
    return {
        "title": "T",
        "letter": "L",
        "missing_reply": "R",
        "real_story": "S",
        "agent_note": "N",
        "theme": "wonder",
        "emotional_arc": ["a", "b"],
        "creative_reasoning_summary": "sum",
        "quality_flags": [],
    }


def test_validate_shape_accepts_valid():
    assert validate_shape(_valid_fields())["title"] == "T"


def test_validate_shape_missing_field():
    fields = _valid_fields()
    del fields["letter"]
    with pytest.raises(MalformedResponseError):
        validate_shape(fields)


def test_validate_shape_empty_string_field():
    fields = _valid_fields()
    fields["title"] = "   "
    with pytest.raises(MalformedResponseError):
        validate_shape(fields)


def test_validate_shape_bad_arc():
    fields = _valid_fields()
    fields["emotional_arc"] = []
    with pytest.raises(MalformedResponseError):
        validate_shape(fields)


# --------------------------------------------------------------------------
# Mock generator
# --------------------------------------------------------------------------

def test_mock_generator_produces_valid_schema():
    out = MockGenerator().generate(_source(), _perspective())
    for f in REQUIRED_FIELDS:
        assert f in out
    # real_story must be grounded in the source facts (mock copies them).
    assert out["real_story"] == _source().factual_summary


def test_mock_generator_reply_differs_from_letter():
    out = MockGenerator().generate(_source(), _perspective())
    assert out["letter"] != out["missing_reply"]


# --------------------------------------------------------------------------
# Bedrock generator with a fake client (no AWS)
# --------------------------------------------------------------------------

class _FakeConverseClient:
    """Mimics bedrock-runtime.converse returning a JSON text block."""

    def __init__(self, payload_text, capture=None):
        self._payload_text = payload_text
        self.capture = capture if capture is not None else {}

    def converse(self, **kwargs):
        self.capture.update(kwargs)
        return {"output": {"message": {"content": [{"text": self._payload_text}]}}}


def test_bedrock_generator_parses_client_response():
    payload = json.dumps(_valid_fields())
    client = _FakeConverseClient(payload)
    gen = BedrockGenerator(model_id="test-model", client=client)
    out = gen.generate(_source(), _perspective())
    assert out["theme"] == "wonder"
    # It called converse with our model id and a system prompt.
    assert client.capture["modelId"] == "test-model"
    assert "system" in client.capture


def test_bedrock_generator_uses_env_model(monkeypatch):
    monkeypatch.setenv("BEDROCK_MODEL_ID", "env-model-xyz")
    client = _FakeConverseClient(json.dumps(_valid_fields()))
    gen = BedrockGenerator(client=client)
    gen.generate(_source(), _perspective())
    assert client.capture["modelId"] == "env-model-xyz"


def test_bedrock_generator_default_model_when_unset(monkeypatch):
    monkeypatch.delenv("BEDROCK_MODEL_ID", raising=False)
    client = _FakeConverseClient(json.dumps(_valid_fields()))
    gen = BedrockGenerator(client=client)
    assert gen.model_id == DEFAULT_MODEL_ID


def test_bedrock_generator_malformed_response_raises():
    client = _FakeConverseClient("the model refused to produce json")
    gen = BedrockGenerator(model_id="m", client=client)
    with pytest.raises(MalformedResponseError):
        gen.generate(_source(), _perspective())


def test_build_user_prompt_includes_facts_and_perspective():
    prompt = build_user_prompt(_source(), _perspective())
    assert _source().factual_summary in prompt
    assert "astronaut" in prompt
    assert "wonder" in prompt


# --------------------------------------------------------------------------
# Field defaulting (robustness to compact models that blank derivable fields)
# --------------------------------------------------------------------------

def test_generator_defaults_blank_theme_and_real_story():
    """A model that returns the creative core but blanks derivable fields
    (e.g. Nova 2 Lite leaving 'theme' empty) should still yield a valid
    artifact via safe, non-fabricating defaults."""
    fields = _valid_fields()
    fields["theme"] = ""          # blank
    del fields["real_story"]      # missing
    fields["emotional_arc"] = []  # empty
    payload = json.dumps(fields)
    gen = BedrockGenerator(model_id="m", client=_FakeConverseClient(payload))
    out = gen.generate(_source(), _perspective())
    assert out["theme"] == _perspective().emotional_theme      # from perspective
    assert out["real_story"] == _source().factual_summary       # from curated facts
    assert out["emotional_arc"]                                 # non-empty


def test_generator_still_requires_creative_core():
    """Defaulting must NOT paper over a missing letter (a real quality issue)."""
    fields = _valid_fields()
    fields["letter"] = ""
    gen = BedrockGenerator(model_id="m", client=_FakeConverseClient(json.dumps(fields)))
    with pytest.raises(MalformedResponseError):
        gen.generate(_source(), _perspective())
