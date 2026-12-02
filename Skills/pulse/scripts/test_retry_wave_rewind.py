#!/usr/bin/env python3
"""Regression test: `pulse retry` must rewind active_wave to the retried drop's wave.

Bug: R4 wave-death escalation left active_wave advanced past a failed blocking
drop (via _advance_wave treating failed/dead as terminal). retry_drop() reset
the drop to pending but left active_wave on the later wave, so get_ready_drops()
filtered the drop out and retry was a no-op until meta.json was hand-edited.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))

import pulse
from pulse import get_ready_drops, retry_drop


class RetryWaveRewindTest(unittest.TestCase):
    def _meta(self):
        return {
            "status": "blocked",
            "blocked_reason": "All blocking drops in W1 are dead/failed with retries exhausted",
            "waves": {"W1": ["D1.1"], "W2": ["D2.1"]},
            "active_wave": "W2",
            "drops": {
                "D1.1": {"status": "failed", "blocking": True, "depends_on": [], "retry_count": 2},
                "D2.1": {"status": "pending", "blocking": True, "depends_on": ["D1.1"]},
            },
        }

    def test_retry_rewinds_wave_and_unblocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            builds = Path(tmp)
            (builds / "slug").mkdir()
            (builds / "slug" / "meta.json").write_text(json.dumps(self._meta()))
            store = {}
            with mock.patch.object(pulse, "BUILDS_DIR", builds), \
                 mock.patch.object(pulse, "load_meta", lambda s: json.loads((builds / s / "meta.json").read_text())), \
                 mock.patch.object(pulse, "save_meta", lambda s, m: store.update(m)), \
                 mock.patch.object(pulse, "update_status_md", lambda s, m: None):
                retry_drop("slug", "D1.1")
            self.assertEqual(store["active_wave"], "W1")
            self.assertEqual(store["status"], "active")
            self.assertNotIn("blocked_reason", store)
            self.assertEqual(store["drops"]["D1.1"]["status"], "pending")
            self.assertIn("D1.1", get_ready_drops(store))

    def test_retry_does_not_rewind_forward(self):
        meta = self._meta()
        meta["active_wave"] = "W1"
        meta["status"] = "active"
        with tempfile.TemporaryDirectory() as tmp:
            builds = Path(tmp)
            (builds / "slug").mkdir()
            store = {}
            with mock.patch.object(pulse, "BUILDS_DIR", builds), \
                 mock.patch.object(pulse, "load_meta", lambda s: json.loads(json.dumps(meta))), \
                 mock.patch.object(pulse, "save_meta", lambda s, m: store.update(m)), \
                 mock.patch.object(pulse, "update_status_md", lambda s, m: None):
                retry_drop("slug", "D2.1")
            self.assertEqual(store["active_wave"], "W1")


if __name__ == "__main__":
    unittest.main()
