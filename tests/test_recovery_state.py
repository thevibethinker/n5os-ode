"""Recovery journals must bind every settled phase to its actual state."""
import copy
import unittest
from unittest.mock import patch

import test_forward_recovery as fixtures
from test_profiles import io, layers


class RecoveryStateTests(unittest.TestCase):
    setUp = fixtures.ForwardRecoveryTests.setUp
    save_profile = fixtures.ForwardRecoveryTests.save_profile
    cli = fixtures.ForwardRecoveryTests.cli
    install = fixtures.ForwardRecoveryTests.install
    state = fixtures.ForwardRecoveryTests.state
    snapshot = fixtures.ForwardRecoveryTests.snapshot
    copied_source = fixtures.ForwardRecoveryTests.copied_source
    modify_release = fixtures.ForwardRecoveryTests.modify_release
    args = fixtures.ForwardRecoveryTests.args
    receipt = fixtures.ForwardRecoveryTests.receipt

    def test_verified_manifest_cannot_rewind_to_payload_complete(self):
        self.install()
        source = self.copied_source()
        self.modify_release(source)
        original_write = io.Tree.write

        def interrupted(tree, name, data, mode=0o600, create_only=False):
            original_write(tree, name, data, mode, create_only)
            if name == ".ode/transaction.json" and "manifest" in io.decode(data)["metadata"]["verified"]:
                raise OSError("synthetic settled manifest interruption")

        with patch.object(io, "SOURCE", source), patch.object(io.Tree, "write", interrupted):
            with self.assertRaisesRegex(OSError, "settled manifest"):
                layers.sync(self.args(update=True, profile=None), self.receipt())
        transaction = io.decode((self.target / ".ode/transaction.json").read_bytes())
        # Neither altered release bytes nor a different valid source plan may resume it.
        before = self.snapshot()
        readme = source / "README.md"
        valid_readme = readme.read_bytes()
        readme.write_bytes(b"Unmanifested source edit.\n")
        self.cli("--update", source=source, success=False)
        self.assertEqual(self.snapshot(), before)
        readme.write_bytes(valid_readme)
        manifest = source / "installer/manifest.json"
        valid_manifest = manifest.read_bytes()
        changed = io.decode(valid_manifest)
        changed["version"] = "another-plan"
        manifest.write_bytes(io.encoded(changed))
        self.cli("--update", source=source, success=False)
        self.assertEqual(self.snapshot(), before)
        manifest.write_bytes(valid_manifest)
        earlier = copy.deepcopy(transaction["initial_state"])
        earlier["owned"] = copy.deepcopy(transaction["result"]["owned"])
        path = self.target / ".ode/manifest.json"
        path.write_bytes(io.encoded(earlier))
        before = self.snapshot()
        self.cli("--update", "--dry-run", source=source, success=False)
        self.assertEqual(self.snapshot(), before)
        self.cli("--update", source=source, success=False)
        self.assertEqual(self.snapshot(), before)
        path.write_bytes(io.encoded(transaction["result"]))
        self.cli("--update", source=source)
        self.assertEqual(self.state(), transaction["result"])
        self.assertFalse((self.target / ".ode/transaction.json").exists())


if __name__ == "__main__":
    unittest.main()
