"""Receiver choice: files, shared library, or standalone Git history."""

import unittest
from unittest.mock import patch

import test_transfer as fx

# isort: split
import engine as e
import layout
import reconcile


class Layout(unittest.TestCase):
    def setUp(self):
        self.f = fx.Transfer()
        self.f.setUp()
        self.f.independent = False
        self.addCleanup(self.f.doCleanups)
        self.root = self.f.B / "skills"
        self.dest = self.root / "sample"

    def test_default_is_files_and_preserves_changes(self):
        a = self.f.make()
        plan = self.f.plan("sample")
        row = plan["rows"]["sample"]
        self.assertEqual(row.get("layout"), "native")
        self.assertEqual(row["source"], e.fingerprint(e.inventory(a)))
        self.assertFalse(self.dest.exists())
        self.f.apply(plan, "sample")
        self.assertFalse((self.dest / ".git").exists())
        self.assertEqual(self.f.sync("sample")["rows"]["sample"]["action"], "IDENTICAL")
        (a / "assets").mkdir()
        (a / "assets/update").write_text("upstream")
        fx.commit(a)
        self.f.sync("sample", "--confirm", "sample")
        self.assertEqual((self.dest / "assets/update").read_text(), "upstream")
        (self.dest / "assets/update").write_text("mine")
        self.assertEqual(self.f.plan("sample")["rows"]["sample"]["action"], "RETAINED")
        self.assertEqual((self.dest / "assets/update").read_text(), "mine")

    def test_uncommitted_plain_copy_requires_verified_baseline(self):
        self.f.make(git_repo=False, body="incoming")
        self.f.make(home=self.f.B, git_repo=False, body="mine")
        row = self.f.plan("sample")["rows"]["sample"]
        self.assertEqual(row["action"], "DECISION_REQUIRED")
        self.assertIn("mine", (self.dest / "SKILL.md").read_text())

    def test_generated_bootstrap_does_not_require_git_on_destination(self):
        import test_compare

        fixture = test_compare.Compare()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        fixture.helper(fixture.A)
        (fixture.a / "change").touch()
        test_compare.commit(fixture.a)
        msg = fixture.call("sample", "--handoff", "--return-host", "peer")["handoff"]
        self.assertIn("installed_snapshot", msg)
        self.assertNotIn("--layout independent", msg)
        self.assertIn("skill_manage", msg)
        self.assertNotIn("exact installed hash", msg)

    def test_no_git_identity_needed_for_files(self):
        self.f.make(git_repo=False)
        fx.git(self.root, "config", "--global", "--unset", "user.name")
        fx.git(self.root, "config", "--global", "--unset", "user.email")
        self.f.sync("sample")
        self.assertFalse((self.dest / ".git").exists())
        self.assertTrue((self.dest / "SKILL.md").is_file())

    def library(self):
        fx.git(self.root, "init", "-qb", "main")
        (self.root / "elsewhere").touch()
        return fx.commit(self.root)

    def test_partial_library_refused_before_object_reads(self):
        self.library()
        for key, value in (
            ("remote.origin.promisor", "true"),
            ("extensions.partialClone", "origin"),
            ("remote.origin.partialCloneFilter", "blob:none"),
        ):
            fx.git(self.root, "config", key, value)
            for guard in (layout.library_state, reconcile.independent):
                with (
                    self.subTest(key=key, guard=guard.__name__),
                    patch.object(e, "command", wraps=e.command) as run,
                ):
                    with self.assertRaisesRegex(e.Stop, "partial|promisor"):
                        guard(self.root, self.dest)
                    for call in run.call_args_list:
                        self.assertTrue(
                            set(call.args[0]).isdisjoint(
                                {"ls-tree", "ls-files", "cat-file", "HEAD^{commit}"}
                            )
                        )
            fx.git(self.root, "config", "--unset", key)
        (self.root / ".git/objects/pack/residual.promisor").touch()
        with self.assertRaisesRegex(e.Stop, "promisor"):
            layout.library_state(self.root, self.dest)

    def test_git_reads_never_lazy_fetch(self):
        head = self.library()
        with patch.object(e, "command", wraps=e.command) as run:
            self.assertEqual(e.oid(self.root), head)
        self.assertEqual(run.call_args.kwargs["env"].get("GIT_NO_LAZY_FETCH"), "1")

    def test_files_never_skip_scanning_or_overlay_decisions(self):
        a = self.f.make()
        (a / "private.pem").touch()
        fx.commit(a)
        self.assertEqual(self.f.plan("sample")["rows"]["sample"]["action"], "BLOCKED")
        (a / "private.pem").unlink()
        self.f.contract(a, "adapted", 1)
        self.assertEqual(self.f.plan("sample")["rows"]["sample"]["action"], "BLOCKED")
