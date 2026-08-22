"""
THE UNSENT - Artifact publishing.

Publishing turns a successful run into the public, static website's data:

    latest.json              -> the newest artifact (homepage "Today's Unsent")
    archive/<date>.json      -> the full artifact for a given day
    index.json               -> archive list + real coverage stats + last-run
                                activity (the "Proof of Autonomy" panel)

Two backends share one interface:
    S3Publisher     -> production (Amazon S3 static website / bucket)
    LocalPublisher  -> demo / tests (writes into web/data/)

Nothing here is hard-coded into the frontend; the site fetches these files at
runtime, so the archive stays live and current without a rebuild.
"""

from __future__ import annotations

import json
import os
from typing import Dict, List, Optional

from .models import Artifact, LedgerEntry
from .memory import compute_coverage

LATEST_KEY = "latest.json"
INDEX_KEY = "index.json"
ACTIVITY_KEY = "activity.json"


def _archive_key(date: str) -> str:
    return f"archive/{date}.json"


def build_index(
    entries: List[LedgerEntry],
    last_run: Optional[Dict] = None,
    generated_at: str = "",
) -> Dict:
    """Build the archive index the website consumes.

    Contains a lightweight list of every artifact, the real coverage
    aggregates for the Humanity Ledger visualization, and the last-run
    activity summary. All numbers are derived from actual stored entries.
    """
    artifacts = [
        {
            "generation_date": e.generation_date,
            "artifact_id": e.artifact_id,
            "title": e.title,
            "era": e.era,
            "geography": e.geography,
            "role": e.role,
            "relationship": e.relationship,
            "emotional_theme": e.emotional_theme,
            "narrative_perspective": e.narrative_perspective,
            "letter_type": e.letter_type,
            "novelty_score": e.novelty_score,
            "subject": e.subject,
            "status": e.status,
        }
        for e in entries
    ]
    return {
        "generated_at": generated_at,
        "count": len(artifacts),
        "artifacts": artifacts,
        "coverage": compute_coverage(entries),
        "last_run": last_run or {},
    }


# ---------------------------------------------------------------------------
# Local publisher (demo / tests)
# ---------------------------------------------------------------------------

class LocalPublisher:
    """Writes artifacts and index files into a local directory (web/data)."""

    def __init__(self, base_dir: str):
        self.base_dir = base_dir
        os.makedirs(os.path.join(base_dir, "archive"), exist_ok=True)

    def _write(self, key: str, data: Dict) -> None:
        path = os.path.join(self.base_dir, key)
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
        os.replace(tmp, path)

    def _read(self, key: str) -> Optional[Dict]:
        path = os.path.join(self.base_dir, key)
        try:
            with open(path, "r", encoding="utf-8") as fh:
                return json.load(fh)
        except (FileNotFoundError, json.JSONDecodeError):
            return None

    def put_artifact(self, artifact: Artifact) -> None:
        data = artifact.to_dict()
        self._write(_archive_key(artifact.generation_date), data)
        self._write(LATEST_KEY, data)

    def get_artifact(self, date: str) -> Optional[Dict]:
        return self._read(_archive_key(date))

    def put_index(self, index: Dict) -> None:
        self._write(INDEX_KEY, index)
        self._write(ACTIVITY_KEY, index.get("last_run", {}))


# ---------------------------------------------------------------------------
# S3 publisher (production)
# ---------------------------------------------------------------------------

class S3Publisher:
    """Writes artifacts and index files to an Amazon S3 bucket."""

    def __init__(self, bucket: str, client=None, prefix: str = ""):
        import boto3  # lazy import

        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.client = client or boto3.client("s3")

    def _full_key(self, key: str) -> str:
        return f"{self.prefix}/{key}" if self.prefix else key

    def _put(self, key: str, data: Dict) -> None:
        self.client.put_object(
            Bucket=self.bucket,
            Key=self._full_key(key),
            Body=json.dumps(data, ensure_ascii=False).encode("utf-8"),
            ContentType="application/json",
            CacheControl="no-cache",
        )

    def _get(self, key: str) -> Optional[Dict]:
        try:
            resp = self.client.get_object(Bucket=self.bucket, Key=self._full_key(key))
            return json.loads(resp["Body"].read().decode("utf-8"))
        except self.client.exceptions.NoSuchKey:
            return None

    def put_artifact(self, artifact: Artifact) -> None:
        data = artifact.to_dict()
        self._put(_archive_key(artifact.generation_date), data)
        self._put(LATEST_KEY, data)

    def get_artifact(self, date: str) -> Optional[Dict]:
        return self._get(_archive_key(date))

    def put_index(self, index: Dict) -> None:
        self._put(INDEX_KEY, index)
        self._put(ACTIVITY_KEY, index.get("last_run", {}))


def get_publisher(
    bucket: Optional[str] = None,
    local_dir: Optional[str] = None,
):
    """Factory mirroring get_ledger's resolution order."""
    if local_dir:
        return LocalPublisher(local_dir)

    env_local = os.environ.get("PUBLISH_LOCAL_DIR")
    if env_local:
        return LocalPublisher(env_local)

    b = bucket or os.environ.get("ARTIFACT_BUCKET")
    if not b:
        raise ValueError(
            "No publisher configured. Set ARTIFACT_BUCKET (S3) or "
            "PUBLISH_LOCAL_DIR (local dir), or pass an argument."
        )
    return S3Publisher(b, prefix=os.environ.get("ARTIFACT_PREFIX", ""))
