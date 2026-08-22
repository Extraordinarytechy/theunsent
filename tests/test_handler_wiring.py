"""Tests for the Lambda handler + env-driven factory wiring.

The idempotency tests inject dependencies directly; these tests instead exercise
the environment-variable resolution path (get_ledger / get_publisher /
get_generator) that the real Lambda uses, without touching AWS.
"""

import json
import os

from agent.app import handler


class _Ctx:
    aws_request_id = "test-req-id-123"


def _env(tmp_path, monkeypatch):
    monkeypatch.setenv("LEDGER_LOCAL_PATH", str(tmp_path / "ledger.json"))
    monkeypatch.setenv("PUBLISH_LOCAL_DIR", str(tmp_path / "web"))
    monkeypatch.setenv("USE_MOCK_BEDROCK", "1")


def test_handler_publishes_via_env_backends(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    out = handler({"generation_date": "2026-08-22"}, _Ctx())
    assert out["status"] == "published"
    assert out["artifact_title"]
    # Files landed in the configured local publish dir.
    latest = json.loads((tmp_path / "web" / "latest.json").read_text())
    assert latest["generation_date"] == "2026-08-22"
    ledger = json.loads((tmp_path / "ledger.json").read_text())
    assert len(ledger) == 1


def test_handler_is_idempotent_across_invocations(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    first = handler({"generation_date": "2026-08-22"}, _Ctx())
    second = handler({"generation_date": "2026-08-22"}, _Ctx())
    assert first["status"] == "published"
    assert second["status"] == "idempotent"


def test_handler_two_days_diverge(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    d1 = handler({"generation_date": "2026-08-22"}, _Ctx())
    d2 = handler({"generation_date": "2026-08-23"}, _Ctx())
    a1 = json.loads((tmp_path / "web" / "archive" / "2026-08-22.json").read_text())
    a2 = json.loads((tmp_path / "web" / "archive" / "2026-08-23.json").read_text())
    assert a1["perspective"]["source_id"] != a2["perspective"]["source_id"]
    assert d1["status"] == "published" and d2["status"] == "published"


def test_handler_uses_request_id_in_execution_id(tmp_path, monkeypatch):
    _env(tmp_path, monkeypatch)
    out = handler({"generation_date": "2026-08-22"}, _Ctx())
    assert out["execution_id"].endswith("test-req-id-123")
