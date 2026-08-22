"""
THE UNSENT - Curated source dataset loader.

Loads the conservative, verifiable historical source events that anchor every
generated letter. The dataset is deliberately bundled with the application
(rather than fetched from a fragile external API) so the autonomous loop is
reliable and reproducible.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import List

from .models import SourceEvent

_HERE = os.path.dirname(os.path.abspath(__file__))
_FILENAME = "historical_sources.json"

# Candidate locations, in priority order. This makes the loader work both in
# local development (canonical file at <repo>/data/) and inside a packaged
# Lambda (a copy bundled next to the package at agent/data/), with no
# environment configuration required.
_CANDIDATES = [
    os.path.join(_HERE, "data", _FILENAME),                          # bundled in package
    os.path.join(_HERE, _FILENAME),                                  # bundled beside package
    os.path.join(os.path.dirname(os.path.dirname(_HERE)), "data", _FILENAME),  # <repo>/data
]
if os.environ.get("LAMBDA_TASK_ROOT"):
    _CANDIDATES.append(
        os.path.join(os.environ["LAMBDA_TASK_ROOT"], "data", _FILENAME)
    )


def dataset_path() -> str:
    """Resolve the dataset path.

    SOURCE_DATASET_PATH always wins if set; otherwise the first existing
    candidate location is used. Falls back to the canonical repo path.
    """
    override = os.environ.get("SOURCE_DATASET_PATH")
    if override:
        return override
    for candidate in _CANDIDATES:
        if os.path.exists(candidate):
            return candidate
    return _CANDIDATES[-1]  # canonical repo path (yields a clear error if absent)


def load_sources(path: str | None = None) -> List[SourceEvent]:
    """Load and validate the curated source events.

    Raises:
        FileNotFoundError: if the dataset file is missing.
        ValueError: if the dataset is empty or contains duplicate ids.
    """
    resolved = path or dataset_path()
    with open(resolved, "r", encoding="utf-8") as fh:
        raw = json.load(fh)

    if not isinstance(raw, list) or not raw:
        raise ValueError("Source dataset must be a non-empty JSON array.")

    sources = [SourceEvent.from_dict(item) for item in raw]

    ids = [s.id for s in sources]
    if len(set(ids)) != len(ids):
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        raise ValueError(f"Duplicate source ids in dataset: {dupes}")

    return sources


@lru_cache(maxsize=1)
def load_sources_cached() -> tuple:
    """Cached load for the Lambda runtime (dataset never changes at runtime)."""
    return tuple(load_sources())
