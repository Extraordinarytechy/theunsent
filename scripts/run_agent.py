#!/usr/bin/env python3
"""
THE UNSENT - Agent runner CLI.

Runs the real autonomous pipeline (selector -> memory -> generator ->
self-critique -> publish -> remember) locally, writing artifacts the static
website can read. This is the SAME code path the Lambda uses; only the ledger
and publisher backends differ (local files vs DynamoDB/S3).

Examples
--------
Run one day with the offline mock model (no AWS required):
    python scripts/run_agent.py --demo

Run today using real Amazon Bedrock (requires AWS creds + model access):
    python scripts/run_agent.py --bedrock

Simulate a week to populate the archive (mock):
    python scripts/run_agent.py --demo --days 7

Reset local data and start fresh:
    python scripts/run_agent.py --demo --days 5 --reset
"""

import argparse
import os
import shutil
import sys
from datetime import datetime, timedelta, timezone

# Make the agent package importable when run from the repo root.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "src"))

from agent.app import run_agent               # noqa: E402
from agent.dataset import load_sources        # noqa: E402
from agent.memory import LocalLedger          # noqa: E402
from agent.publisher import LocalPublisher    # noqa: E402
from agent.generator import MockGenerator, get_generator  # noqa: E402

DEFAULT_WEB_DATA = os.path.join(_ROOT, "web", "data")


def _dates_ending_today(days: int, end_date: str | None):
    end = (
        datetime.strptime(end_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        if end_date
        else datetime.now(timezone.utc)
    )
    start = end - timedelta(days=days - 1)
    return [(start + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days)]


def main() -> int:
    parser = argparse.ArgumentParser(description="Run THE UNSENT agent locally.")
    parser.add_argument("--date", help="Generation date YYYY-MM-DD (default: today UTC).")
    parser.add_argument("--days", type=int, default=1,
                        help="Run this many consecutive days ending on --date/today.")
    parser.add_argument("--demo", action="store_true",
                        help="Use the offline mock model (no AWS).")
    parser.add_argument("--bedrock", action="store_true",
                        help="Use real Amazon Bedrock (requires AWS access).")
    parser.add_argument("--reset", action="store_true",
                        help="Delete local web/data before running.")
    parser.add_argument("--out", default=DEFAULT_WEB_DATA,
                        help="Directory to publish artifacts into.")
    args = parser.parse_args()

    if args.bedrock and args.demo:
        parser.error("Choose either --demo or --bedrock, not both.")

    web_dir = args.out
    ledger_path = os.path.join(web_dir, "ledger.json")

    if args.reset and os.path.isdir(web_dir):
        shutil.rmtree(web_dir)
        print(f"[reset] cleared {web_dir}")

    os.makedirs(web_dir, exist_ok=True)

    sources = load_sources()
    ledger = LocalLedger(ledger_path)
    publisher = LocalPublisher(web_dir)

    # Default to the mock generator locally unless --bedrock is requested.
    if args.bedrock:
        generator = get_generator(force_mock=False)
        mode = "bedrock"
    else:
        generator = MockGenerator()
        mode = "mock"

    dates = _dates_ending_today(max(args.days, 1), args.date)

    print(f"THE UNSENT - local run ({mode})")
    print(f"  sources : {len(sources)}")
    print(f"  output  : {web_dir}")
    print(f"  dates   : {dates[0]} .. {dates[-1]} ({len(dates)} day(s))")
    print("-" * 60)

    published = 0
    for d in dates:
        result = run_agent(
            generation_date=d,
            sources=sources,
            ledger=ledger,
            publisher=publisher,
            generator=generator,
        )
        art = result.artifact or {}
        persp = art.get("perspective", {})
        summary = (
            f"{persp.get('era','?')}/{persp.get('role','?')}/"
            f"{persp.get('emotional_theme','?')}"
            if persp else "-"
        )
        print(
            f"  {d}  [{result.status:>13}]  "
            f"novelty={result.novelty_score:>5.2f}  "
            f"{art.get('title','(no title)')[:44]:<44}  {summary}"
        )
        if result.status == "published":
            published += 1

    print("-" * 60)
    print(f"Done. published={published}  total_in_ledger={ledger.count()}")
    print(f"View: open web/index.html (served over http) after generating data.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
