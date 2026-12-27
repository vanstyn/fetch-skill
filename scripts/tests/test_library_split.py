"""Receiver-local split rehearsals in disposable, private profiles only."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

import test_transfer as fx
from test_transfer import commit, git


class Split(unittest.TestCase):
    def setUp(self):
        self.f = fx.Transfer()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.root = self.f.B / "skills"
        self.one = self.f.make("tools/one", self.f.B, False)
        self.two = self.f.make("two", self.f.B, False)
        git(self.root, "init", "-q", "-b", "main")
        (self.root / "notes").write_text("not part of either skill")
        self.first = commit(self.root, "mixed private subject")
        self.other = self.f.make("tools/other", self.f.B)

    def cli(self, *args, error=False):
        import launch

        # The test runner has already selected the real runtime. A disposable
        # home has no install ledger: exercise dispatch without a second bootstrap.
        script, args = launch.dispatch(["split", *args])
        self.assertEqual(script, "library_split.py")
        return self.direct(*args, error=error)

    def direct(self, *args, error=False):
        result = subprocess.run(
            [
                sys.executable,
                "-s",
                "-P",
                "-B",
                str(fx.SCRIPTS / "library_split.py"),
                *args,
            ],
            cwd=self.f.base,
            env=self.f.env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode != 0, error, result.stderr or result.stdout)
        return json.loads(result.stdout)

    def test_plan_scopes_parent_and_skips_independent(self):
        git(self.root, "branch", "keep")
        index = self.root / ".git/index"
        before = index.read_bytes(), index.stat().st_mtime_ns
        plan = self.cli()
        self.assertRegex(plan["id"], r"^[0-9a-f]{64}$")
        self.assertEqual(plan, self.cli())
        self.assertEqual(plan["head"], self.first)
        self.assertEqual(set(plan["skills"]), {"tools/one", "two"})
        self.assertEqual(plan["independent"]["tools/other"]["parent"], "untracked")
        self.assertEqual(plan["residual"], ["notes"])
        self.assertEqual(plan["mixed"][self.first], ["tools/one", "two", "(residual)"])
        self.assertEqual(plan["refs"]["refs/heads/keep"], self.first)
        self.assertNotIn("mixed private subject", str(plan))
        self.assertIn("messages", str(plan["risks"]))
        self.assertEqual(before, (index.read_bytes(), index.stat().st_mtime_ns))
        self.assertEqual(list(self.f.B.iterdir()), [self.root])

    def test_unmanaged_and_dirty_state_are_blockers_without_status_or_filters(self):
        (self.one / "local").touch()
        (self.root / ".git/info/exclude").write_text("local\n")
        (self.one / "SKILL.md").write_text("modified")
        git(self.root, "update-index", "--assume-unchanged", "tools/one/SKILL.md")
        (self.two / "pending").touch()
        git(self.root, "add", "two/pending")
        (self.root / "empty").mkdir()
        report = self.cli(error=True)
        self.assertIn("tools/one/local", report["unmanaged"])
        self.assertIn("empty/", report["unmanaged"])
        self.assertIn("tools/one/SKILL.md", report["dirty"])
        self.assertIn("two/pending", report["dirty"])
        self.assertNotIn("id", report)

    def test_parent_extras_require_explicit_preservation_and_never_ship(self):
        outside = self.root / ".catalog"
        outside.mkdir()
        marker = outside / "local.json"
        marker.write_text("local only")
        self.assertNotIn("id", self.cli(error=True))
        plan = self.cli("--leave-extras")
        self.assertEqual(plan["unmanaged"], [".catalog/local.json"])
        self.assertTrue(plan["leave_extras"])
        self.cli("--replay", plan["id"], error=True)
        out = self.cli("--leave-extras", "--replay", plan["id"])
        self.assertFalse((Path(out["review"]) / ".catalog").exists())
        self.assertEqual(marker.read_text(), "local only")
        (self.one / "pending").touch()
        self.assertNotIn("id", self.cli("--leave-extras", error=True))

    def test_fresh_honors_parent_identity_policy(self):
        git(self.root, "config", "user.name", "Receiver")
        git(self.root, "config", "user.email", "receiver@example.invalid")
        git(self.root, "config", "user.useConfigOnly", "true")
        out = self.cli("--fresh", self.cli()["id"])
        repo = Path(out["review"]) / "two"
        self.assertEqual(
            git(repo, "log", "-1", "--format=%ae"), "receiver@example.invalid"
        )

    def test_refuse_unsafe_administration(self):
        admin = self.root / ".git"
        for rel in (
            "hooks/reference-transaction",
            "index.lock",
            "objects/info/alternates",
            "shallow",
            "objects/pack/bad.promisor",
        ):
            with self.subTest(rel=rel):
                p = admin / rel
                p.parent.mkdir(exist_ok=True)
                p.touch()
                p.chmod(0o700)
                self.assertTrue(self.cli(error=True)["error"])
                p.unlink()
        git(self.root, "config", "core.hooksPath", "tools")
        self.assertIn("hooksPath", self.cli(error=True)["error"])

    def test_links_aliases_and_overlapping_ownership(self):
        p = self.two / "link"
        p.symlink_to(self.one / "SKILL.md")
        self.assertIn("link", self.cli(error=True)["error"])
        p.unlink()
        p.hardlink_to(self.one / "SKILL.md")
        self.assertIn("link", self.cli(error=True)["error"])
        p.unlink()
        alias = self.f.make("other/one", self.f.B, False)
        self.assertIn("duplicate", self.cli(error=True)["error"])
        (alias / "SKILL.md").unlink()
        alias.rmdir()
        alias.parent.rmdir()
        git(self.one, "init", "-q", "-b", "main")
        self.assertIn("overlap", self.cli(error=True)["error"])

    def test_fresh_is_new_private_snapshot_only_with_exact_opt_in(self):
        (self.one / "program").write_bytes(b"not for execution")
        (self.one / "program").chmod(0o700)
        git(self.root, "add", "tools/one/program")
        git(self.root, "commit", "-qm", "update")
        plan = self.cli()
        for option in ("--source", "--host"):
            with self.subTest(option=option):
                with self.assertRaisesRegex(SystemExit, "active receiver's library"):
                    self.cli(option, "elsewhere")
                refusal = self.direct(option, "elsewhere", error=True)
                self.assertIn("private rehearsal only", refusal["error"])
        for args in [
            ("--fr", plan["id"]),
            ("--fresh", plan["id"][:16]),
            ("--fresh", plan["id"], "--replay", plan["id"]),
        ]:
            self.assertTrue(self.cli(*args, error=True)["error"])
        git(self.root, "branch", "new-ref")
        self.assertIn("stale", self.cli("--fresh", plan["id"], error=True)["error"])
        self.assertEqual(list(self.f.B.iterdir()), [self.root])
        plan = self.cli()
        out = self.cli("--fresh", plan["id"])
        review = Path(out["review"])
        self.assertFalse(review.is_relative_to(self.root))
        self.assertTrue(review.is_relative_to(self.f.base))
        self.assertEqual(review.stat().st_mode & 0o777, 0o700)
        self.assertFalse((review / "tools/other").exists())
        self.assertEqual(set(out["prepared"]), set(plan["skills"]))
        for rel, tip in out["prepared"].items():
            repo = review / rel
            self.assertEqual(git(repo, "rev-parse", "HEAD"), tip)
            self.assertEqual(git(repo, "rev-list", "--count", "HEAD"), "1")
            self.assertEqual(
                git(repo, "rev-parse", "HEAD^{tree}"),
                git(self.root, "rev-parse", "HEAD:" + rel),
            )
            self.assertEqual(git(repo, "status", "--short", "--ignored"), "")
            self.assertNotIn("mixed private subject", git(repo, "log", "--format=%B"))
            self.assertFalse((self.root / rel / ".git").exists())
        self.assertEqual(plan, self.cli())

    def test_replay_preserves_raw_credit_dates_messages_and_deletions_only(self):
        old = self.one / "former"
        old.write_text("a former implementation")
        git(self.root, "add", "tools/one/former")
        git(
            self.root,
            "commit",
            "-qm",
            "old\n\nDetail here.",
            "--date=2004-03-04T10:27:00+04:30",
            "--author=Other <other@example.invalid>",
        )
        git(self.root, "rm", "-qr", "tools/one")
        git(self.root, "commit", "-qm", "remove one")
        git(self.root, "restore", "--source", self.first, "--", "tools/one")
        git(self.root, "add", "tools/one")
        git(self.root, "commit", "-qm", "restore one")
        (self.root / "notes").write_text("parent only")
        git(self.root, "add", "notes")
        git(self.root, "commit", "-qm", "unrelated")
        plan = self.cli()
        out = self.cli("--replay", plan["id"])
        repo = Path(out["review"]) / "tools/one"
        rows = plan["skills"]["tools/one"]
        self.assertEqual(len(rows), 4)
        self.assertIsNone(rows[2][1])
        tips = git(repo, "rev-list", "--reverse", "HEAD").splitlines()
        for tip, (rev, tree) in zip(tips, rows, strict=True):

            def credit(p, oid):
                return git(p, "cat-file", "commit", oid).split("\nauthor ", 1)[1]

            self.assertEqual(credit(repo, tip), credit(self.root, rev))
            if tree:
                self.assertEqual(git(repo, "rev-parse", tip + "^{tree}"), tree)
            else:
                self.assertEqual(git(repo, "ls-tree", tip), "")
        self.assertEqual(
            git(repo, "show", tips[1] + ":former"), "a former implementation"
        )
        self.assertFalse((repo / "former").exists())
        actual = set(
            git(
                repo, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)"
            ).splitlines()
        )
        for rev in (
            self.first,
            "HEAD:two",
            "HEAD:two/SKILL.md",
            "HEAD:notes",
            "HEAD^{tree}",
        ):
            self.assertNotIn(git(self.root, "rev-parse", rev), actual)
        self.assertFalse((repo / ".git/objects/info/alternates").exists())
        self.assertEqual(git(repo, "remote"), "")
        self.assertEqual(git(repo, "status", "--short"), "")
        self.assertEqual(
            git(repo.parent.parent / "two", "rev-list", "--count", "HEAD"), "1"
        )
        self.assertEqual(plan, self.cli())

    def test_nested_independent_and_aliased_skill_identity_are_ambiguous(self):
        desc = self.two / "SKILL.md"
        original = desc.read_text()
        desc.write_text(original.replace("name: two", "name: one"))
        git(self.root, "commit", "-qam", "identity mismatch")
        self.assertIn("identity", self.cli(error=True)["error"])
        desc.write_text(original)
        git(self.root, "commit", "-qam", "restore name")
        plan = self.cli()
        self.assertIn("identity", self.cli("--replay", plan["id"], error=True)["error"])
        self.assertEqual(list(self.f.B.iterdir()), [self.root])
        self.f.make("two/nested", self.f.B)
        self.assertIn("nested", self.cli(error=True)["error"])

    def test_ignored_independent_is_reported_but_not_imported(self):
        (self.root / ".git/info/exclude").write_text("tools/other/\n")
        (self.other / "local").touch()
        plan = self.cli()
        self.assertEqual(plan["independent"]["tools/other"]["parent"], "ignored")
        self.assertNotIn("tools/other", plan["skills"])
        self.assertFalse(plan["unmanaged"])

    def test_merge_is_not_flattened_and_old_rehearsal_cannot_be_reused(self):
        pin = self.cli()["id"]
        git(self.root, "switch", "-qc", "side")
        (self.root / "notes").write_text("side change")
        git(self.root, "commit", "-qam", "side")
        git(self.root, "switch", "-q", "main")
        git(self.root, "merge", "--no-ff", "-qm", "merge", "side")
        self.assertIn("merge", self.cli("--replay", pin, error=True)["error"])
        self.assertEqual(list(self.f.B.iterdir()), [self.root])

    def test_no_ancestor_aliases_and_no_hidden_filter_invocations(self):
        (self.root / ".gitattributes").write_text("*.md filter=demo\n")
        git(self.root, "add", ".gitattributes")
        git(self.root, "commit", "-qm", "library policy")
        git(self.root, "config", "filter.demo.clean", "false")
        git(self.root, "config", "filter.demo.required", "true")
        pin = self.cli()["id"]
        self.assertTrue(self.cli("--fresh", pin)["review"])
        linked = self.f.base / "alias"
        linked.symlink_to(self.f.B, target_is_directory=True)
        self.f.env["HERMES_HOME"] = str(linked)
        self.assertIn("link", self.cli(error=True)["error"])

    def test_decline_replacements_and_unsafe_template_policy(self):
        git(self.root, "config", "init.templateDir", "tools")
        self.assertIn("configuration", self.cli(error=True)["error"])
        git(self.root, "config", "--unset", "init.templateDir")
        (self.root / "notes").write_text("branch motion")
        git(self.root, "commit", "-qam", "change")
        git(self.root, "replace", "HEAD", self.first)
        self.assertIn("replacement", self.cli(error=True)["error"])
