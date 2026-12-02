#!/usr/bin/env python3

import json
import tempfile
import unittest
from pathlib import Path

import pulse
import pulse_safety
import pulse_safety


class IntegrationTestEvidenceTest(unittest.TestCase):
    def write_results(self, root: Path, payload: dict) -> Path:
        path = root / "INTEGRATION_RESULTS.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        return path

    def test_recorded_zero_test_false_positive_is_rejected(self) -> None:
        recorded = {
            "slug": "network-access-engine",
            "total": 0,
            "passed": 0,
            "failed": 0,
            "results": [],
            "all_passed": True,
            "message": "No integration tests defined",
        }
        with tempfile.TemporaryDirectory() as tmp:
            passed, executed = pulse.validate_integration_test_evidence(
                self.write_results(Path(tmp), recorded),
                process_returncode=0,
            )
        self.assertFalse(passed)
        self.assertEqual(executed, 0)

    def test_positive_test_count_still_passes(self) -> None:
        control = {
            "slug": "control",
            "total": 2,
            "passed": 2,
            "failed": 0,
            "results": [
                {"name": "one", "passed": True},
                {"name": "two", "passed": True},
            ],
            "all_passed": True,
        }
        with tempfile.TemporaryDirectory() as tmp:
            passed, executed = pulse.validate_integration_test_evidence(
                self.write_results(Path(tmp), control),
                process_returncode=0,
            )
        self.assertTrue(passed)
        self.assertEqual(executed, 2)

    def test_positive_count_with_failed_process_is_rejected(self) -> None:
        control = {"total": 1, "passed": 0, "failed": 1, "all_passed": False}
        with tempfile.TemporaryDirectory() as tmp:
            passed, executed = pulse.validate_integration_test_evidence(
                self.write_results(Path(tmp), control),
                process_returncode=1,
            )
        self.assertFalse(passed)
        self.assertEqual(executed, 1)

    def test_finalization_records_zero_test_evidence_as_failure(self) -> None:
        recorded = {
            "slug": "network-access-engine",
            "total": 0,
            "passed": 0,
            "failed": 0,
            "results": [],
            "all_passed": True,
            "message": "No integration tests defined",
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build_dir = root / "zero-test-build"
            build_dir.mkdir()
            (build_dir / "meta.json").write_text(
                json.dumps({"slug": "zero-test-build", "status": "complete", "drops": {}}),
                encoding="utf-8",
            )

            class ProcessResult:
                returncode = 0
                stdout = "No tests defined"

            original_builds = pulse.BUILDS_DIR
            original_run = pulse.subprocess.run
            pulse.BUILDS_DIR = root

            def fake_run(command, **kwargs):
                if "pulse_integration_test.py" in str(command):
                    (build_dir / "INTEGRATION_RESULTS.json").write_text(
                        json.dumps(recorded), encoding="utf-8"
                    )
                return ProcessResult()

            pulse.subprocess.run = fake_run
            try:
                result = __import__("asyncio").run(pulse.finalize_build("zero-test-build"))
            finally:
                pulse.subprocess.run = original_run
                pulse.BUILDS_DIR = original_builds

        self.assertFalse(result["success"])
        self.assertEqual(
            result["integration_tests"],
            {"passed": False, "executed": 0, "output": "No tests defined"},
        )


    def test_safety_main_returns_nonzero_for_failed_verification(self) -> None:
        original_argv = __import__("sys").argv
        original_verify = pulse_safety.verify_artifacts
        __import__("sys").argv = ["pulse_safety.py", "verify", "broken-build"]
        pulse_safety.verify_artifacts = lambda _slug: {
            "passed": False,
            "summary": {"verified": 0, "total_artifacts": 1, "missing": 1},
        }
        try:
            result = pulse_safety.main()
        finally:
            pulse_safety.verify_artifacts = original_verify
            __import__("sys").argv = original_argv
        self.assertEqual(result, 1)



class ArtifactSafetyExitTest(unittest.TestCase):
    def test_failed_result_returns_nonzero(self) -> None:
        original_verify = pulse_safety.verify_artifacts
        original_argv = __import__("sys").argv
        pulse_safety.verify_artifacts = lambda _slug: {
            "passed": False,
            "summary": {"verified": 0, "total_artifacts": 1, "missing": 1},
        }
        __import__("sys").argv = ["pulse_safety.py", "verify", "synthetic"]
        try:
            self.assertEqual(pulse_safety.main(), 1)
        finally:
            pulse_safety.verify_artifacts = original_verify
            __import__("sys").argv = original_argv

    def test_external_routes_are_deferred_not_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build = root / "external-build"
            deposits = build / "deposits"
            deposits.mkdir(parents=True)
            (deposits / "D1.1.json").write_text(json.dumps({
                "drop_id": "D1.1",
                "artifacts": ["https://example.com/private", "zo.space route /private"],
            }), encoding="utf-8")
            original_builds = pulse_safety.BUILDS_DIR
            pulse_safety.BUILDS_DIR = root
            try:
                result = pulse_safety.verify_artifacts("external-build")
            finally:
                pulse_safety.BUILDS_DIR = original_builds
        self.assertTrue(result["passed"])
        self.assertEqual(result["summary"]["external"], 2)
        self.assertEqual(result["summary"]["missing"], 0)


if __name__ == "__main__":
    unittest.main()
