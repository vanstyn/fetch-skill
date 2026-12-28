"""Receiver attribution in disposable checkouts; never print inferred identities."""

import tempfile
import unittest
from pathlib import Path

import test_transfer as fx

# isort: split
import engine as e
import reconcile


class Identity(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.env = fx.fixture(self, home, home / "profile")
        self.repo = home / "sample"
        e.init(self.repo)

    def test_unconfigured_checkout_follows_git_without_printing_host_values(self):
        repo = self.repo
        roles = [
            e.git(repo, "var", f"GIT_{role}_IDENT", ok=(0, 128))
            for role in ("AUTHOR", "COMMITTER")
        ]
        self.env.update(
            GIT_AUTHOR_NAME="Ignored", GIT_COMMITTER_EMAIL="ignored@invalid"
        )
        (repo / "change").touch()
        fx.git(repo, "add", "change")
        if any(role.returncode for role in roles):
            # Some hosts can't supply a usable domain. Never synthesize one.
            with self.assertRaises(e.Stop):
                e.save(repo, "local change")
            return
        expected = [
            role.stdout.decode().rsplit(" ", 2)[0].replace(" <", "'s Hermes <")
            for role in roles
        ]
        e.save(repo, "local change")
        saved = fx.git(repo, "log", "-1", "--format=%an <%ae>%n%cn <%ce>")
        self.assertTrue(saved.splitlines() == expected, "not Git's native identity")
        self.assertFalse(Path(self.env["GIT_CONFIG_GLOBAL"]).exists())
        self.assertEqual(fx.git(repo, "log", "-1", "--format=%B"), "local change")

    def test_snapshot_and_merge_use_receiver_not_disposable_git_config(self):
        repo = self.repo
        fx.git(repo, "config", "user.useConfigOnly", "true")
        fx.git(repo, "config", "user.name", "Local User")
        fx.git(repo, "config", "user.email", "local@example.invalid")
        self.env["PULL_SKILL_MODEL_CORE"] = "Example4"
        key = "a" * 64
        files = {"data": (False, b"first")}
        action, first = e.import_snapshot(repo, files, key, "fixture")
        self.assertEqual(action, "IMPORTED")
        (repo / "local").touch()
        local = fx.commit(repo)
        files["data"] = (False, b"second")
        action, second = e.import_snapshot(repo, files, key, "fixture")
        self.assertEqual(action, "MERGED")
        self.assertEqual(fx.git(repo, "log", "-1", "--format=%P"), f"{local} {second}")
        expected = "Local User|local@example.invalid|Local User (Hermes/Example4)|"
        for tip in (first, second, "HEAD"):
            saved = fx.git(repo, "log", "-1", "--format=%an|%ae|%cn|%ce", tip)
            self.assertTrue(saved == expected, "commit did not use receiver identity")
            message = fx.git(repo, "log", "-1", "--format=%B", tip)
            self.assertTrue(message.startswith("[AI] "))
            self.assertTrue(message.endswith("Co-Authored-By: Hermes/Example4"))
            if tip != "HEAD":
                self.assertIn(f"Pull-Skill-Snapshot: {key}\n", message)

    def test_config_only_refusal_applies_inside_snapshot_staging(self):
        repo = self.repo
        fx.git(repo, "config", "user.useConfigOnly", "true")
        fx.git(repo, "config", "author.name", "Receiver")
        fx.git(repo, "config", "author.email", "private@example.invalid")
        self.env["PULL_SKILL_MODEL_CORE"] = "Example4"
        with self.assertRaisesRegex(e.Stop, "git config") as error:
            e.import_snapshot(repo, {"data": (False, b"fixture")}, "a" * 64, "test")
        self.assertNotIn("private", str(error.exception))
        self.assertFalse(fx.git(repo, "for-each-ref"))

    def test_invalid_or_empty_fields_are_not_repaired_by_fallback(self):
        repo = self.repo
        fx.git(repo, "config", "user.name", "Receiver")
        fx.git(repo, "config", "user.email", "local@example.invalid")
        for key, value in (
            ("author.name", ""),
            ("author.name", "private<name>"),
            ("committer.email", "private\naddress"),
            ("committer.email", ""),
            ("user.email", "  "),
        ):
            with self.subTest(key=key, value=value):
                fx.git(repo, "config", key, value)
                with self.assertRaises(e.Stop) as error:
                    e.git(repo, "var", "GIT_AUTHOR_IDENT", person=True)
                self.assertNotIn("private", str(error.exception))
            fx.git(repo, "config", "--unset", key)

    def test_model_uses_local_author_and_committer_without_global_identity(self):
        self.env["PULL_SKILL_MODEL_CORE"] = "Example4"
        for key, value in (
            ("user.useConfigOnly", "true"),
            ("author.name", "Local Author"),
            ("author.email", "author@example.invalid"),
            ("committer.name", "Local Recorder"),
            ("committer.email", "recorder@example.invalid"),
        ):
            fx.git(self.repo, "config", key, value)
        (self.repo / "change").touch()
        fx.git(self.repo, "add", "change")
        e.save(self.repo, "receiver change")
        saved = fx.git(self.repo, "log", "-1", "--format=%an|%ae|%cn|%ce")
        expected = (
            "Local Author|author@example.invalid|Local Recorder (Hermes/Example4)|"
        )
        self.assertTrue(saved == expected, "commit did not use native Git roles")
        self.assertEqual(
            fx.git(self.repo, "log", "-1", "--format=%B"),
            "[AI] receiver change\n\nCo-Authored-By: Hermes/Example4",
        )


class InstalledIdentity(unittest.TestCase):
    def setUp(self):
        self.f = fx.Transfer()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.dest = self.f.B / "skills/tools/sample"

    def include_user(self, pattern, filename, settings):
        config = self.f.base / filename
        config.write_text("[user]\n" + settings + "\n")
        fx.git(
            self.dest,
            "config",
            "--global",
            f"includeIf.gitdir:{pattern}.path",
            str(config),
        )

    def require_email(self):
        fx.git(self.dest, "config", "--global", "--unset", "user.email")
        fx.git(self.dest, "config", "--global", "user.useConfigOnly", "true")

    def paired_checkouts(self):
        src = self.f.make("tools/sample")
        e.init(self.dest)
        e.integrate(self.dest, e.fetch(self.dest, str(src), "HEAD"))
        return src

    def test_workspace_honors_installed_and_direct_receiver_identity(self):
        src = self.paired_checkouts()
        for repo, content in ((src, "incoming"), (self.dest, "local")):
            (repo / "change").write_text(content)
            fx.commit(repo)
        tip = e.fetch(self.dest, str(src), "HEAD")
        self.require_email()
        self.include_user(
            self.dest / ".git", "receiver.conf", "email = receiver@example.invalid"
        )
        # A direct call has no plan scope. Only the supplied repo has an email.
        (self.f.base / "receiver.conf").write_text("")
        fx.git(self.dest, "config", "user.email", "local@example.invalid")
        row = {}
        reconcile.workspace(self.dest, "sample", tip, row, {})
        work = Path(row["reconciliation"]["workspace"])
        self.assertEqual(e.oid(work, "MERGE_HEAD"), tip)
        self.assertEqual(row["reconciliation"]["conflicts"], ["change"])
