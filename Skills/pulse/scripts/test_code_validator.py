#!/usr/bin/env python3
"""Regression tests for pulse_code_validator empty-function detection.

Origin: health-tech-event-radar W2.3 false positive (2026-07-30) — a
`typing.Protocol` interface method with a `...` body was flagged as an
empty production function and failed the drop.
"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from pulse_code_validator import scan_file


def _scan(source: str):
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(source)
        path = Path(f.name)
    try:
        return scan_file(path)
    finally:
        path.unlink()


def _empty_pass_names(issues):
    return [i["message"] for i in issues["critical"] if i["type"] == "empty_pass"]


class TestEmptyFunctionDetection(unittest.TestCase):
    def test_protocol_method_stub_not_flagged(self):
        issues = _scan(
            "from typing import Protocol, Any\n"
            "class CalendarContract(Protocol):\n"
            "    def create_tentative_hold(self, *, event: Any, match_key: str) -> str: ...\n"
        )
        self.assertEqual(_empty_pass_names(issues), [])

    def test_qualified_protocol_base_not_flagged(self):
        issues = _scan(
            "import typing\n"
            "class C(typing.Protocol):\n"
            "    def method(self) -> None: ...\n"
        )
        self.assertEqual(_empty_pass_names(issues), [])

    def test_abstractmethod_not_flagged(self):
        issues = _scan(
            "import abc\n"
            "class Base(abc.ABC):\n"
            "    @abc.abstractmethod\n"
            "    def run(self) -> None: ...\n"
        )
        self.assertEqual(_empty_pass_names(issues), [])

    def test_overload_not_flagged(self):
        issues = _scan(
            "from typing import overload\n"
            "@overload\n"
            "def f(x: int) -> int: ...\n"
            "@overload\n"
            "def f(x: str) -> str: ...\n"
            "def f(x):\n"
            "    return x\n"
        )
        self.assertEqual(_empty_pass_names(issues), [])

    def test_genuinely_empty_function_still_flagged(self):
        issues = _scan(
            "def do_work():\n"
            "    pass\n"
        )
        self.assertEqual(len(_empty_pass_names(issues)), 1)

    def test_empty_method_in_normal_class_still_flagged(self):
        issues = _scan(
            "class Service:\n"
            "    def handle(self):\n"
            "        ...\n"
        )
        self.assertEqual(len(_empty_pass_names(issues)), 1)

    def test_docstring_only_function_still_flagged(self):
        issues = _scan(
            'def noop():\n'
            '    """Does nothing yet."""\n'
            '    pass\n'
        )
        self.assertEqual(len(_empty_pass_names(issues)), 1)


if __name__ == "__main__":
    unittest.main()
