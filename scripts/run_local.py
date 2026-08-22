#!/usr/bin/env python3
"""
THE UNSENT - One-command local demo.

Populates the local archive with several days of artifacts using the offline
mock model, so you can immediately open the website and see the full experience
(today's letter, the archive, the Humanity Ledger visualization, and the Agent
Activity panel) without waiting for a scheduled run or using AWS.

Usage:
    python scripts/run_local.py            # 7 days, fresh archive
    python scripts/run_local.py --days 14  # more history

This is a thin wrapper around run_agent.py --demo --reset.
"""

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import run_agent as runner  # noqa: E402


def main() -> int:
    days = 7
    # Allow "--days N" passthrough for convenience.
    if "--days" in sys.argv:
        try:
            days = int(sys.argv[sys.argv.index("--days") + 1])
        except (IndexError, ValueError):
            pass

    sys.argv = ["run_agent.py", "--demo", "--reset", "--days", str(days)]
    return runner.main()


if __name__ == "__main__":
    raise SystemExit(main())
