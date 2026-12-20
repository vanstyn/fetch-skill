"""Real Git in disposable homes; the SSH double executes only our local probes."""

import json
import os
import shutil
import unittest
from unittest.mock import patch

import test_supplements as fixtures
import test_transfer as tt

# isort: split
import engine as e
import policy
import sources


class Enclosed(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.Supplements()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.home = self.fx.fx.A
        self.lib = self.home / "skills"
        self.skill = self.fx.fx.make("group/sample", git_repo=False)
        self.md = self.skill / "SKILL.md"
        self.helper = self.skill / "scripts/hello world.py"
        self.helper.parent.mkdir()
        self.asset = self.skill / "scripts/kept.sh"
        self.asset.write_text("exit 1\n")
        self.asset.chmod(0o755)
        (self.lib / ".gitattributes").write_text("**/kept.sh export-ignore\n")
        (self.lib / ".gitignore").write_text("ignored/\n")
        (self.lib / "unrelated").write_text("unrelated history")
        tt.git(self.lib, "init", "-q", "-b", "main")
        self.rev = tt.commit(self.lib)
        self.dest = self.fx.dest

    def peer(self, *selected, **opts):
        return self.fx.peer(
            name="sample",
            personal_peer=True,
            from_library=self.rev,
            working_file=list(selected),
            **opts,
        )

    def test_exact_working_files_and_clean_blobs_local_and_ssh(self):
        self.md.write_text(self.md.read_text() + "Working instructions\n")
        self.helper.write_text("raise SystemExit(1)\n")
        self.helper.chmod(0o755)
        (self.lib / "unrelated").write_text("outside this scope")
        (self.skill / "ignored").mkdir()
        (self.skill / "ignored/other").write_text("never import")
        selected = ["SKILL.md", "scripts/hello world.py"]
        expected = {
            "SKILL.md": (False, self.md.read_bytes()),
            "scripts/hello world.py": (True, self.helper.read_bytes()),
            "scripts/kept.sh": (True, self.asset.read_bytes()),
        }
        index = self.lib / ".git/index"
        before = index.read_bytes(), index.stat().st_mtime_ns
        for opts in ({"source": self.skill}, {"remote": True}):
            with self.subTest(opts=opts):
                peer = self.peer(*selected, **opts)
                tip, files, why = peer.acquire("sample", self.dest)
                self.assertIsNone(tip)
                self.assertEqual(files, expected)
                self.assertFalse(self.dest.exists())
                evidence = json.loads(json.dumps(peer.enclosed["sample"]))
                self.assertEqual(evidence["revision"], self.rev)
                self.assertEqual(evidence["subdir"], "group/sample")
                self.assertEqual(evidence["working_files"], selected)
                for word in (self.rev, "group/sample", "no standalone", *selected):
                    self.assertIn(word, why)
                for word in (
                    str(self.home),
                    "unrelated",
                    "ignored/",
                    "Working instructions",
                ):
                    self.assertNotIn(word, why + json.dumps(evidence))
                peer.recheck("sample")
        self.assertEqual((index.read_bytes(), index.stat().st_mtime_ns), before)

    def blocked_before_payload(self, *names, **opts):
        import enclosed

        with patch.object(sources, "shell", wraps=sources.shell) as shell:
            with self.assertRaises(e.Stop):
                self.peer(*names, **opts).acquire("sample", self.dest)
            self.assertNotIn(
                enclosed._READ, [call.args[0] for call in shell.call_args_list]
            )

    def test_refuse_unsafe_names_before_contact(self):
        with patch.object(sources, "shell", side_effect=AssertionError("contact")):
            for path in (
                "",
                "../other/one",
                "./one",
                "/one",
                "a//b",
                "a\\b",
                "a\nb",
                "scripts/*",
                "a/../one",
                ":(glob)*",
                "--help",
                "$(id)",
                "x/SKILL.md",
                "accounts.yaml",
                "secrets.txt",
                "private/key",
                "state.db",
                "logs/history",
                ".git/config",
                ".gitignore",
                "references/supplements.json",
            ):
                with self.subTest(path=path), self.assertRaises(e.Stop):
                    self.peer(path, remote=True)
            for pair in (("a", "a"), ("a", "A"), ("x", "x/y")):
                with self.assertRaises(e.Stop):
                    self.peer(*pair, remote=True)
            self.rev = "HEAD"
            with self.assertRaises(e.Stop):
                self.peer(remote=True)

    def test_no_unapproved_or_ignored_changes(self):
        self.blocked_before_payload("SKILL.md")  # clean
        self.blocked_before_payload("absent")
        self.md.write_text(self.md.read_text() + "edit")
        self.blocked_before_payload()
        self.helper.write_text("not nominated")
        self.blocked_before_payload("SKILL.md", remote=True)
        self.helper.unlink()
        (self.skill / "ignored").mkdir()
        (self.skill / "ignored/add").touch()
        self.blocked_before_payload("SKILL.md", "ignored/add")
        (self.lib / ".git/info/exclude").write_text("SKILL.md\n")
        self.blocked_before_payload("SKILL.md")

    def test_staging_is_exact_and_partial_or_hidden_work_blocks(self):
        self.md.write_text(self.md.read_text() + "staged text")
        tt.git(self.skill, "add", "SKILL.md")
        self.blocked_before_payload()
        peer = self.peer("SKILL.md")
        self.assertEqual(
            peer.acquire("sample", self.dest)[1]["SKILL.md"][1], self.md.read_bytes()
        )
        self.md.write_text(self.md.read_text() + "unstaged text")
        self.blocked_before_payload("SKILL.md")
        tt.git(self.skill, "restore", "SKILL.md")
        tt.git(self.skill, "update-index", "--assume-unchanged", "SKILL.md")
        self.blocked_before_payload("SKILL.md")
        tt.git(self.skill, "update-index", "--no-assume-unchanged", "SKILL.md")
        self.asset.unlink()
        self.blocked_before_payload("SKILL.md", "scripts/kept.sh")

    def test_links_and_special_files_never_sent(self):
        outside = self.lib / "unrelated"
        self.helper.symlink_to(outside)
        self.blocked_before_payload("scripts/hello world.py")
        self.helper.unlink()
        os.link(outside, self.helper)
        self.blocked_before_payload("scripts/hello world.py", remote=True)
        self.helper.unlink()
        os.mkfifo(self.helper)
        self.blocked_before_payload("scripts/hello world.py")
        self.helper.unlink()
        self.asset.unlink()
        self.asset.symlink_to(outside)
        self.blocked_before_payload("scripts/kept.sh")
        self.rev = tt.commit(self.lib)
        self.blocked_before_payload()

    def test_physical_paths_and_ordinary_library_only(self):
        alias = self.fx.fx.base / "alias"
        alias.symlink_to(self.skill)
        self.blocked_before_payload(source=alias)
        self.blocked_before_payload(source=alias, remote=True)
        self.blocked_before_payload(source=self.lib.as_uri())
        (self.skill.parent / "SKILL.md").touch()
        self.blocked_before_payload(source=self.skill)
        standalone = self.fx.fx.make("sample", home=self.fx.fx.C)
        self.rev = tt.git(standalone, "rev-parse", "HEAD")
        self.blocked_before_payload(source=standalone)
        self.assertFalse((self.fx.work / ".upstream").exists())

    def test_no_hook_filter_or_private_overlay(self):
        flag = self.fx.fx.base / "unsafe"
        for key in ("filter.text.clean", "core.hooksPath", "core.sparseCheckout"):
            with self.subTest(key=key):
                tt.git(self.lib, "config", key, f"touch '{flag}'")
                self.blocked_before_payload()
                self.assertFalse(flag.exists())
                tt.git(self.lib, "config", "--unset", key)
        tt.git(self.lib, "branch", "pull-skill/shared")
        self.blocked_before_payload()
        tt.git(self.lib, "branch", "-D", "pull-skill/shared")
        tt.git(self.lib, "checkout", "-qb", "pull-skill/local")
        self.blocked_before_payload(remote=True)
        tt.git(self.lib, "checkout", "-q", "--detach")
        self.blocked_before_payload()

    def test_failed_git_after_partial_or_empty_output_never_falls_back(self):
        wrapper = self.fx.fx.base / "git"
        real = shutil.which("git")
        wrapper.write_text(
            '#!/bin/sh\nfor arg do\nif [ "$arg" = "$FAIL" ]; then\n'
            '"$REAL_GIT" "$@"; exit 77\nfi\ndone\nexec "$REAL_GIT" "$@"\n'
        )
        wrapper.chmod(0o700)
        for arg in (
            "--verify",
            "ls-files",
            "--others",
            "for-each-ref",
            "hash-object",
            "cat-file",
        ):
            with (
                self.subTest(arg=arg),
                patch.dict(
                    os.environ,
                    REAL_GIT=real,
                    FAIL=arg,
                    PATH=f"{wrapper.parent}{os.pathsep}{os.environ['PATH']}",
                ),
                self.assertRaises(e.Stop),
            ):
                self.peer().acquire("sample", self.dest)

    def test_drift_during_read_and_before_publication(self):
        import enclosed

        self.helper.write_text("one")
        peer = self.peer("scripts/hello world.py", remote=True)
        original = sources.shell

        def race(script, *args, **kw):
            result = original(script, *args, **kw)
            if script == enclosed._READ:
                self.helper.write_text("two")
            return result

        with (
            patch.object(sources, "shell", race),
            self.assertRaisesRegex(e.Stop, "changed"),
        ):
            peer.acquire("sample", self.dest)
        self.assertFalse(peer.pins or peer.enclosed)
        peer.acquire("sample", self.dest)
        self.helper.chmod(0o755)
        with self.assertRaises(e.Stop):
            peer.recheck("sample")
        self.helper.chmod(0o644)
        self.helper.write_text("new")
        with self.assertRaises(e.Stop):
            peer.recheck("sample")
        self.helper.write_text("two")
        peer.recheck("sample")
        (self.lib / "unrelated").write_text("moved HEAD")
        tt.git(self.lib, "commit", "-qam", "other changes")
        with self.assertRaises(e.Stop):
            peer.recheck("sample")
        with self.assertRaises(e.Stop):
            peer.acquire("sample", self.dest)
        self.assertFalse(peer.pins or peer.enclosed)

    def test_native_scan_and_snapshot_line_no_library_objects(self):
        peer = self.peer(source=self.lib)
        _, files, why = peer.acquire("sample", self.dest)
        row = {}
        policy.assess(files, "sample", self.fx.work, row, personal=True)
        self.assertEqual(row["scan"], "safe")
        e.init(self.dest)
        key = e.digest((peer.key + "/" + peer.items["sample"]).encode())
        kind, tip = e.import_snapshot(self.dest, files, key, why)
        self.assertEqual(kind, "IMPORTED")
        self.assertIn(why, tt.git(self.dest, "log", "-1", "--format=%B"))
        self.assertEqual(tt.git(self.dest, "rev-list", "--count", "--all"), "1")
        self.assertFalse(e.oid(self.dest, self.rev))
        self.assertEqual(e.oid(self.dest, "refs/pull-skill/snapshots/" + key), tip)
        self.assertEqual(
            e.import_snapshot(self.dest, files, key, why), ("IDENTICAL", tip)
        )
        self.helper.write_text("receiver collision")
        (self.dest / "scripts/hello world.py").write_text("different local content")
        saved = tt.commit(self.dest)
        _, files, why = self.peer("scripts/hello world.py").acquire("sample", self.dest)
        with self.assertRaisesRegex(e.Stop, "conflict"):
            e.import_snapshot(self.dest, files, key, why)
        self.assertEqual(e.oid(self.dest), saved)
        self.assertEqual(
            (self.dest / "scripts/hello world.py").read_text(),
            "different local content",
        )

    def test_oversized_and_bad_working_content(self):
        with patch.object(e, "MAX_SIZE", 2):
            self.blocked_before_payload()
        for bad in (b"bad\x00", b"\xff", b"api_key = " + b"x" * 20):
            self.helper.write_bytes(bad)
            with self.subTest(bad=bad), self.assertRaises(e.Stop):
                self.peer("scripts/hello world.py").acquire("sample", self.dest)

    def test_other_skills_never_inherit_the_exception(self):
        other = self.fx.fx.make("other", git_repo=False)
        self.rev = tt.commit(self.lib)
        peer = self.peer()
        with self.assertRaisesRegex(e.Stop, "enclosing"):
            peer.acquire(other.name, self.dest)
        self.assertNotIn(other.name, peer.enclosed)
        standalone = self.fx.fx.make("standalone")
        e.init(self.dest)
        peer = self.peer()
        tip, files, _ = peer.acquire(standalone.name, self.dest)
        self.assertEqual(tip, e.oid(standalone))
        self.assertIsNone(files)
        peer.recheck(standalone.name)

    def test_ssh_wire_scope_and_branch_drift(self):
        tt.git(self.lib, "checkout", "-qb", "unrelated-branch-label")
        self.md.write_text(self.md.read_text().replace("Hello", "Updated"))
        peer = self.peer("SKILL.md", remote=True)
        original = sources.shell

        def bounded(script, *args, **kw):
            self.assertGreater(kw["max_bytes"], 0)
            data = original(script, *args, **kw)
            for token in (b"Hello", b"unrelated", b".gitattributes", b".gitignore"):
                self.assertNotIn(token, data)
            return data

        with patch.object(sources, "shell", bounded):
            peer.acquire("sample", self.dest)
        tt.git(self.lib, "checkout", "-q", "main")
        with self.assertRaises(e.Stop):
            peer.recheck("sample")

    def test_truncated_or_appended_payload_and_path_collision(self):
        import enclosed

        original = sources.shell
        for corrupt in (lambda b: b[:-1], lambda b: b + b"!"):

            def damaged(script, *args, corrupt=corrupt, **kw):
                data = original(script, *args, **kw)
                return corrupt(data) if script == enclosed._READ else data

            with patch.object(sources, "shell", damaged), self.assertRaises(e.Stop):
                self.peer().acquire("sample", self.dest)
        (self.skill / "Scripts").mkdir(exist_ok=True)
        (self.skill / "Scripts/other").touch()
        self.blocked_before_payload("Scripts/other")
