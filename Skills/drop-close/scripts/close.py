#!/usr/bin/env python3
"""Compatibility entrypoint for universal close in non-committing worker mode."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from N5.lib.close.cli import main as unified_main


def main() -> int:
    return unified_main(expected_context='drop')


if __name__ == '__main__':
    raise SystemExit(main())
