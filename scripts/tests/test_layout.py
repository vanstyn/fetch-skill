"""Receiver choice: files, shared library, or standalone Git history."""

import unittest
from unittest.mock import patch

import test_transfer as fx

# isort: split
import engine as e
import layout
import pull_skill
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
        self.assertEqual(row.get("layout"), "files")
        self.assertEqual(row["source"], fx.git(a, "rev-parse", "HEAD"))
        self.f.apply(plan, "sample", "--layout", "independent", error=True)
        self.assertFalse(self.dest.exists())
        self.f.apply(plan, "sample")
        self.assertFalse((self.dest / ".git").exists())
        self.assertEqual(self.f.sync("sample")["rows"]["sample"]["action"], "IDENTICAL")
        (a / "update").write_text("upstream")
        fx.commit(a)
        self.f.sync("sample", "--confirm", "sample")
        self.assertEqual((self.dest / "update").read_text(), "upstream")
        (self.dest / "update").write_text("mine")
        self.assertEqual(self.f.plan("sample")["rows"]["sample"]["action"], "BLOCKED")
        self.assertEqual((self.dest / "update").read_text(), "mine")

    def test_shared_receiver_before_first_fetch_at_known_ancestor(self):
        a = self.f.make()
        self.f.make(home=self.f.B, git_repo=False)
        self.library()
        (a / "feature").touch()
        fx.commit(a)
        self.f.sync("sample", "--confirm", "sample")
        self.assertTrue((self.dest / "feature").exists())
        self.assertFalse((self.dest / ".git").exists())

    def test_untracked_ignored_file_and_cross_layout_replay(self):
        self.f.make()
        plan = self.f.plan("sample")
        self.library()
        self.f.apply(plan, "sample", "--confirm", "sample", error=True)
        self.assertFalse(self.dest.exists())
        self.f.sync("sample", "--confirm", "sample")
        (self.root / ".gitignore").write_text("*.local\n")
        fx.commit(self.root)
        (self.dest / "note.local").write_text("keep")
        self.assertEqual(self.f.plan("sample")["rows"]["sample"]["action"], "BLOCKED")

    def test_uncommitted_plain_copy_requires_verified_baseline(self):
        self.f.make(git_repo=False, body="incoming")
        self.f.make(home=self.f.B, git_repo=False, body="mine")
        row = self.f.plan("sample")["rows"]["sample"]
        self.assertEqual(row["action"], "BLOCKED")
        self.assertIn("mine", (self.dest / "SKILL.md").read_text())

    def test_new_ignore_rules_cannot_conceal_part_of_library_payload(self):
        a = self.f.make()
        (a / "component").write_text("required")
        fx.commit(a)
        (a / ".gitignore").write_text("component\n")
        fx.commit(a)
        self.library()
        plan = self.f.plan("sample")
        if plan["rows"]["sample"]["action"] != "BLOCKED":
            failure = self.f.apply(plan, "sample", "--confirm", "sample", error=True)
            self.assertIn("ROLLED_BACK", failure["error"])
        self.assertFalse(self.dest.exists())

    def test_files_documented_update_and_missing_ancestor(self):
        a = self.f.make(git_repo=False)
        self.f.sync("sample")
        (a / "added").touch()
        plan = self.f.plan("sample", "--review")
        row = plan["rows"]["sample"]
        self.assertEqual(row["changes"], {"added": "added"})
        self.assertFalse((self.dest / "added").exists())
        self.f.apply(plan, "sample", error=True)
        self.f.apply(plan, "sample", "--confirm", "sample")
        self.assertTrue((self.dest / "added").exists())
        other = self.f.make(home=self.f.C, git_repo=False)
        self.assertNotEqual(a, other)
        row = self.f.plan("sample", source=self.f.C / "skills")["rows"]["sample"]
        self.assertEqual(row["action"], "BLOCKED")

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
        self.assertIn("--layout independent", msg)
        self.assertNotIn("exact installed hash", msg)

    def test_existing_repository_stays_independent(self):
        a = self.f.make()
        self.f.sync("sample", "--layout", "independent")
        (a / "another").touch()
        tip = fx.commit(a)
        self.assertEqual(
            self.f.plan("sample", "--layout", "files")["rows"]["sample"]["action"],
            "BLOCKED",
        )
        self.f.sync("sample")
        self.assertEqual(fx.git(self.dest, "rev-parse", "HEAD"), tip)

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

    def test_configured_library_hooks_stop_inspection_and_both_rechecks(self):
        self.f.make()
        self.library()
        shared = self.f.plan("sample")["rows"]["sample"]
        nested = self.f.plan("sample", "--independent-receiver")["rows"]["sample"]
        fx.git(self.root, "config", "core.hooksPath", "sample/hooks")
        row = self.f.plan("sample")["rows"]["sample"]
        self.assertEqual(row["action"], "BLOCKED")
        self.assertIn("hooksPath", row["reason"])
        fx.git(self.root, "config", "--unset", "core.hooksPath")
        include = self.f.base / "library.conf"
        include.write_text("[core]\n\thooksPath = sample/hooks\n")
        fx.git(
            self.root,
            "config",
            "--global",
            f"includeIf.gitdir:{self.root}/.git.path",
            str(include),
        )
        for row, opts in ((shared, []), (nested, ["--independent-receiver"])):
            opt = pull_skill.parser().parse_args(
                ["inspect", "sample", "--source", str(self.f.A / "skills"), *opts]
            )
            with (
                self.subTest(layout=row["layout"]),
                self.assertRaisesRegex(e.Stop, "hooksPath"),
            ):
                layout.recheck(self.root, self.dest, row, "sample", opt)
        error = self.f.plan("sample", "--independent-receiver", error=True)
        self.assertIn("hooksPath", error["error"])
        self.assertFalse(self.dest.exists())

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

    def test_tracked_rollback_cannot_reuse_first_contact_exception(self):
        a = self.f.make()
        original = fx.git(a, "rev-parse", "HEAD")
        self.library()
        (a / "feature").touch()
        fx.commit(a)
        self.f.sync("sample", "--confirm", "sample")
        fx.commit(self.root)
        (self.dest / "feature").unlink()
        fx.commit(self.root)
        for ref in ("HEAD", original):
            with self.subTest(ref=ref):
                row = self.f.plan("sample", "--ref", ref)["rows"]["sample"]
                self.assertEqual(row["action"], "BLOCKED")
        self.assertFalse((self.dest / "feature").exists())
        fx.git(self.root, "rm", "-qr", "sample")
        fx.commit(self.root)
        self.assertEqual(self.f.plan("sample")["rows"]["sample"]["action"], "BLOCKED")

    def test_identical_or_related_replacement_source_cannot_take_over(self):
        self.f.make()
        self.library()
        self.f.sync("sample", "--confirm", "sample")
        fx.commit(self.root)
        other = self.f.make(home=self.f.C)
        for changed in (False, True):
            if changed:
                (other / "new").touch()
                fx.commit(other)
            with self.subTest(changed=changed):
                row = self.f.plan("sample", source=other.parent)["rows"]["sample"]
                self.assertEqual(row["action"], "BLOCKED")

    def test_noop_does_not_authorize_a_later_plain_overwrite(self):
        a = self.f.make(git_repo=False)
        self.f.make(home=self.f.B, git_repo=False)
        report = self.f.sync("sample")
        self.assertEqual(report["rows"]["sample"]["action"], "IDENTICAL")
        (a / "new").touch()
        self.assertEqual(self.f.plan("sample")["rows"]["sample"]["action"], "BLOCKED")

    def test_plain_category_move_is_a_different_source(self):
        a = self.f.make("first/sample", git_repo=False)
        self.f.sync("sample")
        a.parent.rename(a.parent.with_name("second"))
        for changed in (False, True):
            if changed:
                (self.f.A / "skills/second/sample/new").touch()
            with self.subTest(changed=changed):
                row = self.f.plan("sample")["rows"]["sample"]
                self.assertEqual(row["path"], "first/sample")
                self.assertEqual(row["action"], "BLOCKED")

    def test_git_subtree_requires_descendant_revision_even_on_identical_replay(self):
        a = self.f.make("tools/sample", git_repo=False)
        repo = self.f.A
        e.init(repo)
        first = fx.commit(repo)
        self.f.sync("sample", source=repo.as_uri())
        (a / "new").touch()
        second = fx.commit(repo)
        result = self.f.sync("sample", "--confirm", "sample", source=repo.as_uri())
        row = result["rows"]["sample"]
        self.assertEqual(row["source_revision"], second)
        self.assertEqual(row["source_commit"], second)
        self.assertEqual(row["source_path"], "skills/tools/sample")
        fx.git(repo, "checkout", "-q", "--orphan", "other")
        unrelated = fx.commit(repo, "unrelated, identical files")
        for rev in (first, unrelated):
            with self.subTest(revision=rev):
                row = self.f.plan("sample", "--ref", rev, source=repo.as_uri())["rows"][
                    "sample"
                ]
                self.assertEqual(row["action"], "BLOCKED")
                self.assertIn("history", row["reason"])

    def test_subtree_prefix_is_part_of_the_source_even_with_unchanged_catalog(self):
        self.f.make("tools/sample", git_repo=False)
        repo = self.f.A
        e.init(repo)
        fx.commit(repo)
        self.f.sync("sample", source=repo.as_uri())
        (repo / "skills/tools").rename(repo / "tools")
        (repo / "tools/sample/new").touch()
        fx.commit(repo)
        row = self.f.plan("sample", source=repo.as_uri())["rows"]["sample"]
        self.assertEqual(row["path"], "tools/sample")
        self.assertEqual(row["action"], "BLOCKED")

    def test_whole_git_endpoint_still_accepts_descendants(self):
        a = self.f.make()
        self.f.sync("sample", source=a.as_uri())
        (a / "new").touch()
        tip = fx.commit(a)
        report = self.f.sync("sample", "--confirm", "sample", source=a.as_uri())
        self.assertEqual(report["rows"]["sample"]["source_commit"], tip)
        self.assertTrue((self.dest / "new").is_file())

    def test_scoped_snapshot_keeps_scope_and_does_not_claim_ancestry(self):
        a = self.f.make("tools/sample", git_repo=False)
        repo = self.f.A / "skills"
        e.init(repo)
        args = ("sample", "--personal-peer", "--confirm", "sample", "--from-library")
        self.f.sync(*args, fx.commit(repo))
        (a / "update.py").touch()
        row = self.f.sync(*args, fx.commit(repo))["rows"]["sample"]
        self.assertTrue(row["enclosing"]["fingerprint"])
        self.assertIsNone(row["source_commit"])
        self.assertEqual(row["source_path"], "tools/sample")
        self.assertIn("not checked", row["source_ancestry"])
        a.parent.rename(repo / "moved")
        row = self.f.plan(*args, fx.commit(repo))["rows"]["sample"]
        self.assertEqual(row["action"], "BLOCKED")

    def test_parent_owns_files_but_not_approval(self):
        a = self.f.make()
        head = self.library()
        (self.root / "other").touch()
        fx.git(self.root, "add", "other")
        index = fx.git(self.root, "ls-files", "--stage")
        row = self.f.plan("sample")["rows"]["sample"]
        self.assertEqual(row["layout"], "library")
        self.f.sync("sample", "--confirm", "sample")
        self.assertFalse((self.dest / ".git").exists())
        self.assertEqual(fx.git(self.root, "rev-parse", "HEAD"), head)
        self.assertEqual(fx.git(self.root, "ls-files", "--stage"), index)
        fx.commit(self.root)
        (a / "new").touch()
        fx.commit(a)
        self.f.sync("sample", "--confirm", "sample")
        self.assertTrue((self.dest / "new").exists())
        self.assertFalse((self.dest / ".git").exists())
        self.assertIn(
            "?? sample/new", fx.git(self.root, "status", "--porcelain", "-uall")
        )

    def test_parent_deleted_or_staged_or_dirty_is_protected(self):
        self.f.make()
        self.f.make(home=self.f.B, git_repo=False)
        self.library()
        (self.dest / "SKILL.md").write_text("local edit")
        self.assertEqual(self.f.plan("sample")["rows"]["sample"]["action"], "BLOCKED")
        fx.git(self.root, "add", "sample")
        self.assertEqual(self.f.plan("sample")["rows"]["sample"]["action"], "BLOCKED")
        fx.git(self.root, "rm", "-rf", "sample")
        self.assertEqual(self.f.plan("sample")["rows"]["sample"]["action"], "BLOCKED")

    def test_parent_gitlink_and_plain_refusal(self):
        a = self.f.make()
        self.library()
        fx.git(
            self.root,
            "update-index",
            "--add",
            "--cacheinfo",
            "160000",
            fx.git(a, "rev-parse", "HEAD"),
            "sample",
        )
        self.assertEqual(self.f.plan("sample")["rows"]["sample"]["action"], "BLOCKED")

    def test_files_never_skip_scanning_or_overlay_decisions(self):
        a = self.f.make()
        (a / "private.pem").touch()
        fx.commit(a)
        self.assertEqual(self.f.plan("sample")["rows"]["sample"]["action"], "BLOCKED")
        (a / "private.pem").unlink()
        self.f.contract(a, "adapted", 1)
        self.assertEqual(self.f.plan("sample")["rows"]["sample"]["action"], "BLOCKED")
