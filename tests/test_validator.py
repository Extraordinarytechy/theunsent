"""Tests for the self-critique validator."""

from agent.dataset import load_sources
from agent.models import Perspective
from agent.generator import MockGenerator
from agent.validator import evaluate, Evaluation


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


def test_mock_artifact_passes_validation():
    src, per = _source(), _perspective()
    fields = MockGenerator().generate(src, per)
    ev = evaluate(fields, src, per, novelty_score=0.9)
    assert isinstance(ev, Evaluation)
    assert ev.publish is True
    assert ev.factual_grounding >= 6
    assert ev.reply_quality >= 6
    assert ev.issues == []


def test_low_novelty_blocks_publish():
    src, per = _source(), _perspective()
    fields = MockGenerator().generate(src, per)
    ev = evaluate(fields, src, per, novelty_score=0.1)
    # originality maps from novelty -> ~1.0, below threshold, so no publish.
    assert ev.originality < 6
    assert ev.publish is False


def test_reply_identical_to_letter_fails():
    src, per = _source(), _perspective()
    fields = MockGenerator().generate(src, per)
    fields["missing_reply"] = fields["letter"]
    ev = evaluate(fields, src, per, novelty_score=0.9)
    assert ev.reply_quality == 0.0
    assert ev.publish is False
    assert any("identical" in i for i in ev.issues)


def test_reply_that_summarizes_letter_scores_low():
    src, per = _source(), _perspective()
    fields = MockGenerator().generate(src, per)
    # Make the reply share almost all vocabulary with the letter.
    fields["missing_reply"] = fields["letter"] + " " + fields["letter"]
    ev = evaluate(fields, src, per, novelty_score=0.9)
    assert ev.reply_quality < 6
    assert any("repeats too much" in i for i in ev.issues)


def test_short_letter_flagged():
    src, per = _source(), _perspective()
    fields = MockGenerator().generate(src, per)
    fields["letter"] = "Too short."
    ev = evaluate(fields, src, per, novelty_score=0.9)
    assert ev.creative_quality < 8
    assert any("too short" in i for i in ev.issues)


def test_invented_numbers_hurt_factual_grounding():
    src, per = _source(), _perspective()
    fields = MockGenerator().generate(src, per)
    fields["real_story"] = "In 1492 exactly 3847 people watched the event unfold."
    ev = evaluate(fields, src, per, novelty_score=0.9)
    assert ev.factual_grounding < 8
    assert any("not in the source facts" in i for i in ev.issues)


def test_correction_text_lists_issues():
    src, per = _source(), _perspective()
    fields = MockGenerator().generate(src, per)
    fields["letter"] = "Short."
    ev = evaluate(fields, src, per, novelty_score=0.9)
    text = ev.correction_text()
    assert "too short" in text
    assert text.startswith("-")


def test_evaluation_to_dict_has_all_keys():
    src, per = _source(), _perspective()
    fields = MockGenerator().generate(src, per)
    ev = evaluate(fields, src, per, novelty_score=0.9)
    d = ev.to_dict()
    for k in ["factual_grounding", "originality", "creative_quality",
              "perspective_consistency", "reply_quality", "publish", "issues"]:
        assert k in d
