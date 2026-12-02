"""Replay every persisted write/unlink boundary using a small independent target."""
import copy
import unittest
from unittest.mock import patch

import test_profiles as fixtures
import test_recovery_phase_matrix as matrix

io, layers = fixtures.io, fixtures.layers


class BoundaryTests(unittest.TestCase):
    setUp = matrix.PhaseMatrixTests.setUp
    write = matrix.PhaseMatrixTests.write
    forward_phase = matrix.PhaseMatrixTests.forward_phase

    def snapshot(self):
        return {str(path.relative_to(self.target)): (path.read_bytes(), path.stat().st_mode & 0o777)
                for path in self.target.rglob("*") if path.is_file()}

    def restore(self, snapshot):
        for path in self.target.rglob("*"):
            if path.is_file() and str(path.relative_to(self.target)) not in snapshot:
                path.unlink()
        for name, (data, mode) in snapshot.items():
            self.write(name, data, mode)

    def receipt(self):
        value = fixtures.ProfileTests.receipt(self)
        value.update(verified={}, planned=[])
        return value

    def capture(self, run):
        boundaries = [("before", self.snapshot())]
        original_write, original_remove = io.Tree.write, layers.remove_metadata

        def write(tree, name, data, mode=0o600, create_only=False):
            original_write(tree, name, data, mode, create_only)
            boundaries.append(("write " + name, self.snapshot()))

        def remove(tree, name):
            original_remove(tree, name)
            boundaries.append(("remove " + name, self.snapshot()))

        with patch.object(io.Tree, "write", write), patch.object(layers, "remove_metadata", remove):
            run()
        return boundaries

    def test_forward_resumes_every_write_and_both_cleanup_unlinks(self):
        for name, data in self.base.items():
            self.write(name, data)
        self.forward_phase(0, False, "creating", False)
        args = fixtures.ProfileTests.args(self, update=True, profile=None)
        effective = {key: (data, 0o600) for key, data in self.new.items()}

        def resume():
            transaction = io.decode(self.tree.read(".ode/transaction.json"))
            layers.finish_forward(self.tree, io.Adapter(self.tree, None), transaction, effective, args, self.receipt())

        boundaries = self.capture(resume)
        self.assertIn("remove payload.json", [name for name, _ in boundaries])
        self.assertIn("remove transaction.json", [name for name, _ in boundaries])
        for index, (name, snapshot) in enumerate(boundaries):
            with self.subTest(index=index, boundary=name):
                self.restore(snapshot)
                if self.tree.read(".ode/transaction.json") is not None:
                    resume()
                self.assertEqual(io.decode(self.tree.read(".ode/manifest.json")), self.tx["result"])
                self.assertIsNone(self.tree.read(".ode/transaction.json"))
                self.assertIsNone(self.tree.read(layers.PAYLOAD_JOURNAL))
                for key, data in self.new.items():
                    self.assertEqual(self.tree.read(key[5:]), data)
        self.assertEqual(len(boundaries), 38)

    def test_rollback_resumes_every_write_and_cleanup_unlink(self):
        actual = dict(self.base)
        for name, data in self.steps:
            actual[name] = data
        for name, data in actual.items():
            self.write(name, data)
        args = fixtures.ProfileTests.args(self, update=True, profile=None, rollback=self.tx["id"])
        args.confirm_plan = io.digest(io.encoded({"rollback": self.tx["id"], "snapshot": io.digest(self.generation)}))

        def resume():
            layers.rollback(args, self.receipt())

        boundaries = self.capture(resume)
        self.assertIn("remove rollback.json", [name for name, _ in boundaries])
        for index, (name, snapshot) in enumerate(boundaries):
            with self.subTest(index=index, boundary=name):
                self.restore(snapshot)
                if name != "remove rollback.json":
                    resume()
                self.assertEqual(io.decode(self.tree.read(".ode/manifest.json")), self.tx["previous_state"])
                self.assertIsNone(self.tree.read(".ode/rollback.json"))
                for key, data in self.old.items():
                    self.assertEqual(self.tree.read(key[5:]), data)
        self.assertEqual(len(boundaries), 18)

    def test_pending_remote_put_confirms_exact_readback_without_resending(self):
        # The fixture has one remote resource plus a local changed file.
        tx = copy.deepcopy(self.tx)
        key = "rule/remote"
        old = io.encoded({"instruction": "before"})
        new = io.encoded({"instruction": "after"})
        for state_name in ("initial_state", "previous_state", "result"):
            state = tx[state_name]
            state["owned"].pop("file/a")
            state["owned"][key] = io.stamp(new if state_name == "result" else old, 0o600)
        tx["order"] = [key, "file/b"]
        tx["preimages"].pop("file/a")
        tx["preimages"][key] = layers.packed(old, 0o600)
        self.write(".ode/manifest.json", io.encoded(tx["initial_state"]))
        self.write(".ode/profile.json", io.encoded(tx["previous_profile"]))
        self.write(".ode/pack.json", io.encoded(tx["previous_pack"]))
        self.write("b", self.old["file/b"])
        self.write("kept", self.old["file/kept"])
        self.write(".ode/transaction.json", io.encoded(tx))
        self.write(layers.PAYLOAD_JOURNAL, io.encoded({"id": tx["id"], "plan_sha256": tx["plan_sha256"],
                                                    "verified": 0, "pending": False}))
        remote = old
        sends = []

        class Adapter:
            def request(adapter, operation, requested, **fields):
                nonlocal remote
                self.assertEqual(requested, key)
                if operation == "get":
                    return io.decode(remote)
                sends.append(requested)
                raise OSError("synthetic uncertain remote operation")

        args = fixtures.ProfileTests.args(self, update=True, profile=None, adapter="command", maintenance=True)
        # Binding validation uses the transaction, not this synthetic adapter's transport label.
        effective = {key: (new, 0o600), "file/b": (self.new["file/b"], 0o600),
                     "file/kept": (self.new["file/kept"], 0o600)}

        def resume():
            receipt = self.receipt()
            transaction = io.decode(self.tree.read(".ode/transaction.json"))
            layers.finish_forward(self.tree, Adapter(), transaction, effective, args, receipt)
            return receipt

        with self.assertRaisesRegex(OSError, "uncertain remote"):
            resume()
        before = self.snapshot()
        for _ in range(2):
            self.assertTrue(resume()["failed"])
            self.assertEqual(self.snapshot(), before)
        remote = new
        self.assertFalse(resume()["failed"])
        self.assertEqual(sends, [key])
        self.assertEqual(io.decode(self.tree.read(".ode/manifest.json")), tx["result"])


if __name__ == "__main__":
    unittest.main()
