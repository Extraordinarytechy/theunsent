"""
THE UNSENT - Structured observability.

Every autonomous execution emits structured JSON log lines to stdout, which
CloudWatch captures automatically for a Lambda. A single correlation
(execution) id threads through the whole run so the pipeline can be traced and
so we can *prove* the agent ran without a human.

Canonical step names (used for dashboards / demo narration):
    START, SOURCE_SELECTED, MEMORY_CHECK, PERSPECTIVE_SELECTED,
    BEDROCK_GENERATION, QUALITY_CHECK, PUBLISH, MEMORY_UPDATE,
    SUCCESS, FAILURE
"""

from __future__ import annotations

import json
import logging
import sys
import time
from typing import Any, Dict

# Canonical step names.
START = "START"
SOURCE_SELECTED = "SOURCE_SELECTED"
MEMORY_CHECK = "MEMORY_CHECK"
PERSPECTIVE_SELECTED = "PERSPECTIVE_SELECTED"
BEDROCK_GENERATION = "BEDROCK_GENERATION"
QUALITY_CHECK = "QUALITY_CHECK"
PUBLISH = "PUBLISH"
MEMORY_UPDATE = "MEMORY_UPDATE"
SUCCESS = "SUCCESS"
FAILURE = "FAILURE"

_logger = logging.getLogger("theunsent")
if not _logger.handlers:
    # Emit to stderr: CloudWatch captures both streams, and this lets local
    # CLI runs suppress the structured log firehose with `2>/dev/null` while
    # still printing their own clean summary on stdout.
    _handler = logging.StreamHandler(sys.stderr)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _logger.addHandler(_handler)
_logger.setLevel(logging.INFO)
_logger.propagate = False


class RunLogger:
    """Emits structured, correlated log lines for one execution."""

    def __init__(self, execution_id: str, generation_date: str):
        self.execution_id = execution_id
        self.generation_date = generation_date
        self._t0 = time.time()

    def log(self, step: str, level: str = "INFO", **fields: Any) -> None:
        record: Dict[str, Any] = {
            "ts": round(time.time(), 3),
            "elapsed_s": round(time.time() - self._t0, 3),
            "execution_id": self.execution_id,
            "generation_date": self.generation_date,
            "step": step,
            "level": level,
        }
        record.update(fields)
        line = json.dumps(record, ensure_ascii=False, default=str)
        if level == "ERROR":
            _logger.error(line)
        elif level == "WARNING":
            _logger.warning(line)
        else:
            _logger.info(line)

    def error(self, step: str, **fields: Any) -> None:
        self.log(step, level="ERROR", **fields)

    def warning(self, step: str, **fields: Any) -> None:
        self.log(step, level="WARNING", **fields)
