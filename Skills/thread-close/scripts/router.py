#!/usr/bin/env python3
"""Compatibility alias for the universal close router."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from N5.lib.close.cli import main

if __name__ == '__main__':
    raise SystemExit(main())
