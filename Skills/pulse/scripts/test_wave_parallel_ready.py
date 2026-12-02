#!/usr/bin/env python3
"""Regression test: wave-parallel plans with D<wave>.<n> drop IDs must not be
silently serialized by the legacy stream-order fallback.

Bug: in waves mode, drops named D1.1/D1.2/D1.3 with explicit depends_on=[]
were parsed by get_drop_stream_order() into (stream=1, order=n), and
_can_run_stream_order() then forced sequential execution within the wave,
defeating the plan's declared parallelism.

Fix under test: get_ready_drops() skips the stream-order check when
meta.waves exists and the drop declares an explicit depends_on key —
in waves mode, explicit depends_on is the sole dependency authority.
"""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from pulse import get_ready_drops


def _wave_meta(drop_status: dict[str, str]) -> dict:
    """Build a waves-mode meta with explicit empty depends_on in W1."""
    return {
        "waves": {
            "W1": ["D1.1", "D1.2", "D1.3"],
            "W2": ["D2.1"],
        },
        "active_wave": "W1",
        "drops": {
            "D1.1": {"status": drop_status.get("D1.1", "pending"), "depends_on": []},
            "D1.2": {"status": drop_status.get("D1.2", "pending"), "depends_on": []},
            "D1.3": {"status": drop_status.get("D1.3", "pending"), "depends_on": []},
            "D2.1": {
                "status": drop_status.get("D2.1", "pending"),
                "depends_on": ["D1.1", "D1.2", "D1.3"],
            },
        },
    }


class TestWaveParallelReady(unittest.TestCase):
    def test_all_wave_drops_ready_at_start(self):
        """All W1 drops with depends_on=[] are ready simultaneously."""
        meta = _wave_meta({})
        self.assertEqual(get_ready_drops(meta), ["D1.1", "D1.2", "D1.3"])

    def test_sibling_running_does_not_serialize_wave(self):
        """The observed footgun: D1.1 complete, D1.2 running, D1.3 pending
        with depends_on=[] must be ready — not blocked behind D1.2."""
        meta = _wave_meta({"D1.1": "complete", "D1.2": "running"})
        self.assertEqual(get_ready_drops(meta), ["D1.3"])

    def test_explicit_depends_on_still_gates_next_wave(self):
        """Explicit non-empty depends_on remains authoritative."""
        meta = _wave_meta({"D1.1": "complete", "D1.2": "running"})
        self.assertNotIn("D2.1", get_ready_drops(meta))

    def test_waves_drop_without_depends_on_keeps_stream_order(self):
        """Waves-mode drops that do NOT declare depends_on (legacy-normalized
        plans) keep the sequential stream-order fallback."""
        meta = {
            "waves": {"W1": ["D1.1", "D1.2"]},
            "active_wave": "W1",
            "drops": {
                "D1.1": {"status": "pending"},
                "D1.2": {"status": "pending"},
            },
        }
        self.assertEqual(get_ready_drops(meta), ["D1.1"])

    def test_legacy_mode_stream_order_unchanged(self):
        """No meta.waves: stream-order sequencing still applies even with
        an explicit empty depends_on."""
        meta = {
            "drops": {
                "D1.1": {"status": "pending", "depends_on": []},
                "D1.2": {"status": "pending", "depends_on": []},
            },
        }
        self.assertEqual(get_ready_drops(meta), ["D1.1"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
