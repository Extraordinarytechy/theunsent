"""
THE UNSENT - The Humanity Ledger (persistent creative memory).

The ledger records every perspective the agent has explored so future runs can
deliberately diverge. It is the backbone of the "evolving archive" premise.

Two backends implement the same interface:

- DynamoLedger:  production, backed by an Amazon DynamoDB table.
- LocalLedger:   demo/testing, backed by a JSON file on disk.

Both expose:
    recent(limit)                 -> List[LedgerEntry], most-recent-first
    all()                         -> List[LedgerEntry]
    get_by_date(date)             -> Optional[LedgerEntry]
    put(entry, idempotent=True)   -> bool  (False if the date already existed)
    coverage()                    -> Dict[str, Dict[str, int]]  (for the viz)

Idempotency
-----------
`put(..., idempotent=True)` uses a conditional write keyed on generation_date so
a retried scheduled execution cannot create a second artifact for the same day.
"""

from __future__ import annotations

import json
import os
import threading
from typing import Dict, List, Optional

from .models import LedgerEntry, PERSPECTIVE_DIMENSIONS


# Dimensions surfaced in the coverage visualization on the website.
COVERAGE_DIMENSIONS = ["era", "geography", "role", "narrative_perspective", "emotional_theme"]


class LedgerError(Exception):
    """Raised for unrecoverable ledger failures."""


class DuplicateDateError(Exception):
    """Raised when a non-idempotent put collides with an existing date."""


def _sorted_desc(entries: List[LedgerEntry]) -> List[LedgerEntry]:
    """Most-recent-first ordering by (generation_date, created_at)."""
    return sorted(
        entries,
        key=lambda e: (e.generation_date, e.created_at),
        reverse=True,
    )


def compute_coverage(entries: List[LedgerEntry]) -> Dict[str, Dict[str, int]]:
    """Aggregate real counts per dimension value for the archive visualization."""
    coverage: Dict[str, Dict[str, int]] = {d: {} for d in COVERAGE_DIMENSIONS}
    for e in entries:
        dmap = e.to_perspective().to_dimension_map()
        for dim in COVERAGE_DIMENSIONS:
            val = dmap.get(dim) or "unknown"
            coverage[dim][val] = coverage[dim].get(val, 0) + 1
    return coverage


# ---------------------------------------------------------------------------
# Local file-backed ledger (demo / tests)
# ---------------------------------------------------------------------------

class LocalLedger:
    """A JSON-file-backed ledger for local demo mode and unit tests.

    Not concurrent-safe across processes, but guarded with a lock within one.
    Mirrors the DynamoLedger interface exactly.
    """

    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        if not os.path.exists(path):
            self._write_all([])

    def _read_all(self) -> List[LedgerEntry]:
        try:
            with open(self.path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except (FileNotFoundError, json.JSONDecodeError):
            return []
        return [LedgerEntry.from_dict(d) for d in raw]

    def _write_all(self, entries: List[LedgerEntry]) -> None:
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump([e.to_dict() for e in entries], fh, indent=2, ensure_ascii=False)
        os.replace(tmp, self.path)

    def all(self) -> List[LedgerEntry]:
        return _sorted_desc(self._read_all())

    def recent(self, limit: int = 24) -> List[LedgerEntry]:
        return self.all()[:limit]

    def get_by_date(self, date: str) -> Optional[LedgerEntry]:
        for e in self._read_all():
            if e.generation_date == date:
                return e
        return None

    def put(self, entry: LedgerEntry, idempotent: bool = True) -> bool:
        with self._lock:
            entries = self._read_all()
            existing = next(
                (e for e in entries if e.generation_date == entry.generation_date),
                None,
            )
            if existing is not None:
                if idempotent:
                    return False
                raise DuplicateDateError(entry.generation_date)
            entries.append(entry)
            self._write_all(entries)
            return True

    def coverage(self) -> Dict[str, Dict[str, int]]:
        return compute_coverage(self._read_all())

    def count(self) -> int:
        return len(self._read_all())


# ---------------------------------------------------------------------------
# DynamoDB-backed ledger (production)
# ---------------------------------------------------------------------------

class DynamoLedger:
    """Amazon DynamoDB-backed Humanity Ledger.

    Table design (single table):
        Partition key: pk  (constant "LEDGER" so we can query the whole ledger)
        Sort key:      generation_date  (ISO "YYYY-MM-DD")
    A constant partition key is acceptable here because the archive is small
    (one item per day) and we always want time-ordered scans of the whole set.
    """

    PK_VALUE = "LEDGER"

    def __init__(self, table_name: str, client=None, resource=None):
        import boto3  # imported lazily so tests never need boto3

        self.table_name = table_name
        self._resource = resource or boto3.resource("dynamodb")
        self.table = self._resource.Table(table_name)

    # -- reads ---------------------------------------------------------------

    def _query_all_items(self) -> List[dict]:
        from boto3.dynamodb.conditions import Key

        items: List[dict] = []
        kwargs = {
            "KeyConditionExpression": Key("pk").eq(self.PK_VALUE),
            "ScanIndexForward": False,  # newest first by sort key
        }
        while True:
            resp = self.table.query(**kwargs)
            items.extend(resp.get("Items", []))
            if "LastEvaluatedKey" in resp:
                kwargs["ExclusiveStartKey"] = resp["LastEvaluatedKey"]
            else:
                break
        return items

    def all(self) -> List[LedgerEntry]:
        entries = [LedgerEntry.from_dict(_from_dynamo(i)) for i in self._query_all_items()]
        return _sorted_desc(entries)

    def recent(self, limit: int = 24) -> List[LedgerEntry]:
        return self.all()[:limit]

    def get_by_date(self, date: str) -> Optional[LedgerEntry]:
        resp = self.table.get_item(Key={"pk": self.PK_VALUE, "generation_date": date})
        item = resp.get("Item")
        return LedgerEntry.from_dict(_from_dynamo(item)) if item else None

    # -- writes --------------------------------------------------------------

    def put(self, entry: LedgerEntry, idempotent: bool = True) -> bool:
        item = _to_dynamo(entry.to_dict())
        item["pk"] = self.PK_VALUE
        try:
            self.table.put_item(
                Item=item,
                ConditionExpression="attribute_not_exists(generation_date)",
            )
            return True
        except self._resource.meta.client.exceptions.ConditionalCheckFailedException:
            if idempotent:
                return False
            raise DuplicateDateError(entry.generation_date)

    def coverage(self) -> Dict[str, Dict[str, int]]:
        return compute_coverage(self.all())

    def count(self) -> int:
        return len(self._query_all_items())


# ---------------------------------------------------------------------------
# DynamoDB (de)serialization helpers
#
# DynamoDB via boto3 resource uses Decimal for numbers and rejects floats.
# We store novelty_score as a string-safe number to avoid float issues.
# ---------------------------------------------------------------------------

def _to_dynamo(d: dict) -> dict:
    from decimal import Decimal

    out = dict(d)
    if "novelty_score" in out and out["novelty_score"] is not None:
        out["novelty_score"] = Decimal(str(out["novelty_score"]))
    return out


def _from_dynamo(item: dict) -> dict:
    from decimal import Decimal

    out = dict(item)
    out.pop("pk", None)
    if isinstance(out.get("novelty_score"), Decimal):
        out["novelty_score"] = float(out["novelty_score"])
    return out


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def get_ledger(
    table_name: Optional[str] = None,
    local_path: Optional[str] = None,
):
    """Return the appropriate ledger backend.

    Resolution order:
      1. explicit local_path            -> LocalLedger
      2. LEDGER_LOCAL_PATH env var       -> LocalLedger
      3. explicit table_name / LEDGER_TABLE env -> DynamoLedger
    """
    if local_path:
        return LocalLedger(local_path)

    env_local = os.environ.get("LEDGER_LOCAL_PATH")
    if env_local:
        return LocalLedger(env_local)

    table = table_name or os.environ.get("LEDGER_TABLE")
    if not table:
        raise LedgerError(
            "No ledger backend configured. Set LEDGER_TABLE (DynamoDB) or "
            "LEDGER_LOCAL_PATH (local file), or pass an argument."
        )
    return DynamoLedger(table)
