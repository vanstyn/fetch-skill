"""Parent-protection regressions in disposable library fixtures only."""

import os
import stat
import unittest
from pathlib import Path

import test_library_split as fx
from test_transfer import git


class SplitGuards(unittest.TestCase):
    def setUp(self):
        self.library = fx.Split()
        self.addCleanup(self.library.doCleanups)
        self.library.setUp()
        self.root = self.library.root
        self.cli = self.library.cli

    def test_replay_requires_the_tracked_owner_execute_bit(self):
        program = self.library.one / "program"
        program.write_text("fixture\n")
        program.chmod(0o755)
        git(self.root, "add", "tools/one/program")
        git(self.root, "commit", "-qm", "add executable")
        plan = self.cli()

        program.chmod(0o655)
        report = self.cli("--replay", plan["id"], error=True)
        self.assertEqual(report["dirty"], ["tools/one/program"])
        self.assertNotIn("id", report)
        self.assertNotIn("review", report)

        program.chmod(0o700)
        out = self.cli("--replay", plan["id"])
        repo = Path(out["review"]) / "tools/one"
        self.assertTrue((repo / "program").stat().st_mode & stat.S_IXUSR)
        self.assertEqual(git(repo, "status", "--short"), "")

    def test_unconfigured_split_index_is_refused_without_refreshing_it(self):
        git(self.root, "update-index", "--split-index")
        (shared,) = (self.root / ".git").glob("sharedindex.*")
        # Backdate so a Git read that refreshes the mtime is always visible.
        os.utime(shared, (1, 1))
        before = shared.stat().st_mtime_ns
        with self.subTest(check="refusal"):
            self.assertIn("split index", self.cli(error=True)["error"])
        self.assertEqual(shared.stat().st_mtime_ns, before)
