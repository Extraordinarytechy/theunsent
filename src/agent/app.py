"""
THE UNSENT - Autonomous loop orchestrator + Lambda handler.

Implements the daily creative loop:

    DISCOVER -> SELECT -> CHECK MEMORY -> CHOOSE NOVEL PERSPECTIVE ->
    GENERATE -> SELF-CRITIQUE -> VALIDATE -> PUBLISH -> REMEMBER

Key reliability properties:
- Idempotent per day: a repeated scheduled execution for the same date does not
  create a second artifact (pre-check + conditional ledger write).
- Bounded retries with corrective feedback on quality failure (max 2 retries).
- A quality failure never corrupts the archive: nothing is persisted and the
  run exits with a controlled 'failed_quality' status.
- Infrastructure errors are logged and re-raised so the scheduler can retry
  safely (idempotency makes retries harmless).
- Structured, correlated logs for every step (CloudWatch friendly).
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import observability as obs
from .dataset import load_sources
from .generator import get_generator, GenerationError
from .memory import get_ledger
from .models import Artifact, LedgerEntry, SourceEvent
from .publisher import build_index, get_publisher
from .selector import select_perspective, novelty_signal, DEFAULT_WINDOW
from .validator import evaluate


DEFAULT_MAX_RETRIES = int(os.environ.get("MAX_RETRIES", "2"))


@dataclass
class RunResult:
    status: str                      # "published" | "idempotent" | "failed_quality"
    generation_date: str
    execution_id: str
    artifact: Optional[Dict[str, Any]] = None
    novelty_score: float = 0.0
    attempts: int = 0
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "generation_date": self.generation_date,
            "execution_id": self.execution_id,
            "novelty_score": self.novelty_score,
            "attempts": self.attempts,
            "detail": self.detail,
            "artifact_title": (self.artifact or {}).get("title"),
        }


def _today_utc() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _memory_delta(p) -> str:
    dm = p.to_dimension_map()
    return (
        f"Added: {dm['era']} / {dm['role']} / "
        f"{dm['relationship']} / {dm['emotional_theme']}"
    )


def _build_artifact(
    fields: Dict[str, Any],
    source: SourceEvent,
    perspective,
    novelty_score: float,
    signal: str,
    quality: Dict[str, Any],
    execution_id: str,
    generation_date: str,
) -> Artifact:
    artifact_id = f"unsent-{generation_date}"
    return Artifact(
        artifact_id=artifact_id,
        generation_date=generation_date,
        title=fields["title"],
        letter=fields["letter"],
        missing_reply=fields["missing_reply"],
        real_story=fields["real_story"],
        agent_note=fields["agent_note"],
        theme=fields.get("theme", perspective.emotional_theme),
        emotional_arc=fields.get("emotional_arc", []),
        creative_reasoning_summary=fields.get("creative_reasoning_summary", ""),
        perspective=perspective.to_dimension_map(),
        novelty_score=round(novelty_score, 4),
        novelty_signal=signal,
        memory_delta=_memory_delta(perspective),
        source_reference=source.source_reference,
        content_label="Fictional correspondence based on a real event",
        quality=quality,
        execution_id=execution_id,
        status="published",
    )


def _ledger_entry_from_artifact(artifact: Artifact, subject: str) -> LedgerEntry:
    p = artifact.perspective
    return LedgerEntry(
        artifact_id=artifact.artifact_id,
        generation_date=artifact.generation_date,
        subject_id=p["source_id"],
        subject=subject,
        era=p["era"],
        geography=p["geography"],
        role=p["role"],
        relationship=p["relationship"],
        emotional_theme=p["emotional_theme"],
        narrative_perspective=p["narrative_perspective"],
        letter_type=p["letter_type"],
        novelty_score=artifact.novelty_score,
        title=artifact.title,
        status="published",
        source_id=p["source_id"],
        created_at=_now_iso(),
    )


def _publish_index(publisher, ledger, last_run: Dict[str, Any]) -> None:
    entries = ledger.all()
    index = build_index(entries, last_run=last_run, generated_at=_now_iso())
    publisher.put_index(index)


def run_agent(
    generation_date: Optional[str] = None,
    execution_id: Optional[str] = None,
    *,
    sources: Optional[List[SourceEvent]] = None,
    ledger=None,
    publisher=None,
    generator=None,
    max_retries: int = DEFAULT_MAX_RETRIES,
    window: int = DEFAULT_WINDOW,
) -> RunResult:
    """Execute one autonomous creative run. Dependencies are injectable for tests."""
    generation_date = generation_date or _today_utc()
    execution_id = execution_id or f"unsent-{generation_date}-{uuid.uuid4().hex[:8]}"
    log = obs.RunLogger(execution_id, generation_date)

    # Resolve dependencies (from env if not injected).
    sources = sources if sources is not None else load_sources()
    ledger = ledger if ledger is not None else get_ledger()
    publisher = publisher if publisher is not None else get_publisher()
    generator = generator if generator is not None else get_generator()

    log.log(obs.START, source_count=len(sources), max_retries=max_retries)

    # ---- Idempotency pre-check -------------------------------------------
    existing = ledger.get_by_date(generation_date)
    if existing is not None:
        log.log(
            obs.MEMORY_CHECK,
            idempotent_hit=True,
            note="Artifact already exists for this date; returning it.",
        )
        artifact = publisher.get_artifact(generation_date)
        log.log(obs.SUCCESS, idempotent=True, title=existing.title)
        return RunResult(
            status="idempotent",
            generation_date=generation_date,
            execution_id=execution_id,
            artifact=artifact,
            novelty_score=existing.novelty_score,
            detail="Existing artifact returned (idempotent).",
        )

    # ---- Select a novel perspective --------------------------------------
    history = ledger.recent(window)
    log.log(obs.MEMORY_CHECK, memory_count=ledger.count(), window=window)

    selection = select_perspective(sources, history, seed=generation_date, window=window)
    source = selection.source
    perspective = selection.perspective
    signal = selection.novelty.signal()

    log.log(obs.SOURCE_SELECTED, source_id=source.id, source_title=source.title,
            category=source.category)
    log.log(
        obs.PERSPECTIVE_SELECTED,
        novelty_score=selection.novelty.score,
        novelty_signal=signal,
        perspective=perspective.to_dimension_map(),
        breakdown=selection.novelty.breakdown,
    )

    # ---- Generate + self-critique, with bounded retries ------------------
    correction = None
    evaluation = None
    fields = None
    attempts = 0

    for attempt in range(1, max_retries + 2):  # 1 initial + max_retries
        attempts = attempt
        log.log(obs.BEDROCK_GENERATION, attempt=attempt, has_correction=bool(correction))
        try:
            fields = generator.generate(source, perspective, correction=correction)
        except GenerationError as exc:
            log.warning(obs.BEDROCK_GENERATION, attempt=attempt,
                        error=str(exc), error_type=type(exc).__name__)
            correction = (
                "Your previous response could not be parsed as valid JSON. "
                "Return ONLY a single JSON object with the required keys."
            )
            continue

        evaluation = evaluate(fields, source, perspective, selection.novelty.score)
        log.log(
            obs.QUALITY_CHECK,
            attempt=attempt,
            publish=evaluation.publish,
            scores=evaluation.to_dict(),
        )
        if evaluation.publish:
            break
        correction = evaluation.correction_text()

    # ---- Handle quality failure (controlled, non-corrupting) -------------
    if not (evaluation and evaluation.publish and fields):
        log.error(
            obs.FAILURE,
            reason="quality_threshold_not_met",
            attempts=attempts,
            issues=(evaluation.issues if evaluation else ["generation_unparseable"]),
        )
        return RunResult(
            status="failed_quality",
            generation_date=generation_date,
            execution_id=execution_id,
            attempts=attempts,
            novelty_score=selection.novelty.score,
            detail="Quality threshold not met after retries; nothing published.",
        )

    # ---- Build + persist (REMEMBER) --------------------------------------
    artifact = _build_artifact(
        fields, source, perspective, selection.novelty.score, signal,
        evaluation.to_dict(), execution_id, generation_date,
    )
    entry = _ledger_entry_from_artifact(artifact, subject=source.title)

    reserved = ledger.put(entry, idempotent=True)
    if not reserved:
        # A concurrent execution already published today; return that instead.
        log.log(obs.MEMORY_UPDATE, idempotent=True,
                note="Date reserved by a concurrent run; returning existing.")
        existing_artifact = publisher.get_artifact(generation_date)
        log.log(obs.SUCCESS, idempotent=True)
        return RunResult(
            status="idempotent",
            generation_date=generation_date,
            execution_id=execution_id,
            artifact=existing_artifact,
            detail="Concurrent run already published this date.",
        )
    log.log(obs.MEMORY_UPDATE, memory_delta=artifact.memory_delta,
            memory_count=ledger.count())

    # ---- Publish ---------------------------------------------------------
    last_run = {
        "execution_id": execution_id,
        "generation_date": generation_date,
        "run_at_utc": _now_iso(),
        "status": "completed",
        "source": source.title,
        "source_id": source.id,
        "perspective_summary": (
            f"{perspective.narrative_perspective} \u2192 {perspective.role}"
        ),
        "relationship": perspective.relationship,
        "novelty_score": artifact.novelty_score,
        "novelty_percent": round(artifact.novelty_score * 100),
        "novelty_signal": signal,
        "memory_count": ledger.count(),
        "attempts": attempts,
        "output": "Published",
        "quality": evaluation.to_dict(),
    }

    publisher.put_artifact(artifact)
    _publish_index(publisher, ledger, last_run)
    log.log(obs.PUBLISH, title=artifact.title,
            keys=["latest.json", f"archive/{generation_date}.json", "index.json"])

    log.log(obs.SUCCESS, title=artifact.title,
            novelty_score=artifact.novelty_score, attempts=attempts)

    return RunResult(
        status="published",
        generation_date=generation_date,
        execution_id=execution_id,
        artifact=artifact.to_dict(),
        novelty_score=artifact.novelty_score,
        attempts=attempts,
        detail="Published successfully.",
    )


# ---------------------------------------------------------------------------
# AWS Lambda entry point
# ---------------------------------------------------------------------------

def handler(event: Optional[Dict[str, Any]] = None, context: Any = None) -> Dict[str, Any]:
    """EventBridge Scheduler / manual invocation entry point.

    Optional event fields:
        generation_date: "YYYY-MM-DD" (defaults to today, UTC)
        execution_id:     override the correlation id
    """
    event = event or {}
    generation_date = event.get("generation_date")
    execution_id = event.get("execution_id")

    # Prefer the Lambda request id as the correlation id when available.
    if not execution_id and context is not None:
        aws_req_id = getattr(context, "aws_request_id", None)
        if aws_req_id:
            gd = generation_date or _today_utc()
            execution_id = f"unsent-{gd}-{aws_req_id}"

    try:
        result = run_agent(generation_date=generation_date, execution_id=execution_id)
    except Exception as exc:  # infrastructure error: log + re-raise for retry
        log = obs.RunLogger(execution_id or "unknown", generation_date or _today_utc())
        log.error(obs.FAILURE, error=str(exc), error_type=type(exc).__name__)
        raise

    return result.to_dict()
