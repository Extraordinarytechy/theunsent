"""Pytest configuration: make the `agent` package importable from src/."""
import sys
import pathlib

_SRC = pathlib.Path(__file__).parent / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
