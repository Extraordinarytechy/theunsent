#!/usr/bin/env python3
"""Project health check: validates JSON assets, dataset integrity, and that the
full agent pipeline runs end-to-end with the offline mock. Exits non-zero on any
problem. Safe to run offline (no AWS, no network)."""
import glob
import json
import os
import sys
import tempfile

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, "src"))

problems = []


def check_json_files():
    files = ["data/historical_sources.json"] + glob.glob("web/data/**/*.json", recursive=True)
    for f in files:
        path = os.path.join(_ROOT, f)
        if not os.path.exists(path):
            continue
        try:
            json.load(open(path, encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            problems.append(f"invalid JSON: {f}: {e}")
    print(f"[json] checked {len(files)} files")


def check_dataset():
    from agent.dataset import load_sources
    srcs = load_sources()
    if not (40 <= len(srcs) <= 80):
        problems.append(f"dataset size out of range: {len(srcs)}")
    ids = [s.id for s in srcs]
    if len(set(ids)) != len(ids):
        problems.append("duplicate source ids")
    for s in srcs:
        if not (s.factual_summary and s.people_roles and s.possible_themes):
            problems.append(f"source underspecified: {s.id}")
    print(f"[dataset] {len(srcs)} sources OK")


def check_pipeline():
    from agent.app import run_agent
    from agent.dataset import load_sources
    from agent.memory import LocalLedger
    from agent.publisher import LocalPublisher
    from agent.generator import MockGenerator

    with tempfile.TemporaryDirectory() as d:
        led = LocalLedger(os.path.join(d, "ledger.json"))
        pub = LocalPublisher(os.path.join(d, "web"))
        srcs = load_sources()
        r1 = run_agent(generation_date="2026-08-22", sources=srcs, ledger=led,
                       publisher=pub, generator=MockGenerator())
        r2 = run_agent(generation_date="2026-08-23", sources=srcs, ledger=led,
                       publisher=pub, generator=MockGenerator())
        r3 = run_agent(generation_date="2026-08-22", sources=srcs, ledger=led,
                       publisher=pub, generator=MockGenerator())
        if r1.status != "published":
            problems.append(f"day1 status {r1.status}")
        if r2.status != "published":
            problems.append(f"day2 status {r2.status}")
        if r3.status != "idempotent":
            problems.append(f"idempotency broken: {r3.status}")
        p1 = r1.artifact["perspective"]["source_id"]
        p2 = r2.artifact["perspective"]["source_id"]
        if p1 == p2:
            problems.append("no divergence between consecutive days")
        print(f"[pipeline] d1={p1} d2={p2} idempotent={r3.status} OK")


def main():
    check_json_files()
    check_dataset()
    check_pipeline()
    if problems:
        print("\nPROBLEMS FOUND:")
        for p in problems:
            print("  -", p)
        return 1
    print("\nHEALTHCHECK PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
