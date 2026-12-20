"""Offline working-tree transport checks; no live hosts or profiles."""

import json
import os
import tarfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import test_transfer as tt  # adds the trusted scripts directory to sys.path

# isort: split
import engine as e


class Supplements(unittest.TestCase):
    def setUp(self):
        self.fx = tt.Transfer()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.work = self.fx.base / "work"
        self.work.mkdir()
        self.dest = self.work / "sample"

    def peer(self, *, remote=False, source=None, ref="HEAD", **opts):
        import sources

        if remote:
            shim = self.fx.base / "ssh"
            shim.write_text('#!/bin/sh\nfor last do :; done\nexec sh -c "$last"\n')
            shim.chmod(0o700)
            self.enterContext(
                patch.dict(
                    os.environ, PATH=str(self.fx.base) + os.pathsep + os.environ["PATH"]
                )
            )
        opt = SimpleNamespace(
            source=str(source or self.fx.A),
            host="fixture" if remote else None,
            hermes_home=str(source or self.fx.A),
            user=None,
            port=None,
            subdir=None,
            ref=ref,
            **opts,
        )
        return sources.Peer(opt, self.work, self.fx.B / "skills")

    def test_explicit_paths(self):
        import supplements as s

        self.assertEqual(s.parse([]), {})
        self.assertEqual(s.parse(["sample:bin/run"]), {"sample": ["bin/run"]})
        with self.assertRaises(e.Stop):
            s.parse(["sample:assets/\udcff"])
        self.assertEqual(
            s.parse(["sample:scripts/z.py", "other:doc.txt", "sample:assets/a b"]),
            {"sample": ["assets/a b", "scripts/z.py"], "other": ["doc.txt"]},
        )
        for arg in (
            "no-separator",
            ":a",
            "--bad:file",
            "foo/bar:file",
            "UP:file",
            "sample:",
            "sample:./a",
            "sample:/etc/file",
            "sample:../a",
            "sample:a/../b",
            "sample:a//b",
            "sample:a/",
            r"sample:a\b",
            "sample:a*.sh",
            "sample:[a]",
            "sample:a?",
            "sample:-f",
            "sample:assets/--delete",
            "sample:a:b",
            "sample:a\nb",
            "sample:a;cmd",
            "sample:$(pwd)",
            "sample:.git/config",
            "sample:assets/x",
            "sample:ASSETS/X",
            "sample:assets/x/child",
        ):
            with self.subTest(arg=arg), self.assertRaises(e.Stop):
                s.parse(["sample:assets/x", arg])

    def test_private_and_runtime_paths(self):
        import supplements as s

        for path in (
            "assets/.hidden",
            "assets/.DS_Store",
            "__pycache__/runner.pyc",
            "app.pyc",
            "node_modules/lib/src.js",
            "credentials.json",
            "in/ClientSecret.json",
            "assets/api_key.txt",
            "backup-token.txt",
            "passwords.csv",
            "id_ed25519",
            "assets/private.pem",
            "runtime/events",
            "session.json",
            "logs/current",
            "captures/run.txt",
            "capture/one",
            "assets/cache/state",
            "data.db",
            "history.sqlite-wal",
            "accounts.yaml",
            "messages.mbox",
            "mail.eml",
            "dump.pcap",
            "assets/record.har",
            "assets/file.zip",
            "x/SKILL.md",
            "ghp_" + "x" * 32,
            "config.yaml",
            "assets/profiles/a",
            "trace.jsonl",
            "cookies.txt",
            "assets/snapshot.bin",
            "assets/dump.sql",
            "cache/temp.txt",
        ):
            with self.subTest(path=path), self.assertRaises(e.Stop):
                s.parse(["sample:" + path])

    def test_inventory_only_names(self):
        import supplements as s

        a = self.fx.make("category/sample")
        self.fx.make("plain", git_repo=False)
        (a / ".git/info/exclude").write_text("ignored/\n.env\n")
        for item in (
            "assets/other",
            "a b",
            "ignored/one.txt",
            "credentials.json",
            "ignored/.DS_Store",
            "ignored/__pycache__/a",
            "node_modules/x",
            ".env",
            "ignored/private/fixture",
            "bad\nname",
            "logs/current",
        ):
            (a / item).parent.mkdir(exist_ok=True, parents=True)
            (a / item).write_text("never show file contents")
        before = (a / ".git/index").stat().st_mtime_ns
        for remote in (False, True):
            peer = self.peer(remote=remote)
            inv = s.inventory(peer, "sample")
            self.assertEqual(
                json.loads(json.dumps(inv)),
                {
                    "untracked": ["a b", "assets/other"],
                    "ignored": ["ignored/one.txt"],
                },
            )
            self.assertFalse(s.inventory(peer, "plain"))
        self.assertEqual((a / ".git/index").stat().st_mtime_ns, before)
        self.assertFalse(s.inventory(self.peer(source=a.as_uri()), "sample"))

    def test_strict_even_on_dirty_report(self):
        import sources

        a = self.fx.make()
        (a / ".git/info/exclude").write_text("ignored-*\n")
        (a / "ignored-one").write_text("one")
        (a / "new").write_text("two")
        e.init(self.dest)
        peer = self.peer()  # old callers have no opt.extra
        with self.assertRaisesRegex(e.Stop, "uncommitted"):
            peer.acquire("sample", self.dest)
        self.assertEqual(
            peer.extra_inventory["sample"],
            {"untracked": ["new"], "ignored": ["ignored-one"]},
        )
        self.assertFalse(peer.extras)
        with self.assertRaisesRegex(e.Stop, "uncommitted"):
            sources.probe(a)
        (a / "new").unlink()
        tip, files, _ = peer.acquire("sample", self.dest)
        self.assertEqual(tip, tt.git(a, "rev-parse", "HEAD"))
        self.assertIsNone(files)
        self.assertFalse(peer.extras)
        self.assertEqual(peer.pins["sample"], (a, sources.probe(a), None))
        peer.recheck("sample")
        (a / "ignored-two").write_text("three")
        with self.assertRaisesRegex(e.Stop, "changed"):
            peer.recheck("sample")

    def test_bounded_metadata_and_payload_channel(self):
        import sources

        with self.assertRaisesRegex(e.Stop, "limit"):
            sources.shell("printf 12345", max_bytes=4)
        self.assertEqual(sources.shell("printf 1234", max_bytes=4), b"1234")
        with self.assertRaises(e.Stop) as caught:
            sources.shell("printf 12; echo private-detail >&2; exit 9", max_bytes=4)
        self.assertNotIn("private-detail", str(caught.exception))

    def test_probe_only_exact_untracked_exception(self):
        import sources

        a = self.fx.make()
        before = sources.probe(a)
        chosen = "allowed file"
        (a / chosen).write_text("reviewed")
        with self.assertRaisesRegex(e.Stop, "uncommitted"):
            sources.probe(a)
        self.assertEqual(sources.probe(a, extras=[chosen]), before)
        for other in ("allowed file2", "line\n?? allowed file", ".DS_Store", "a\tfile"):
            (a / other).write_text("not approved")
            with (
                self.subTest(other=other),
                self.assertRaisesRegex(e.Stop, "uncommitted"),
            ):
                sources.probe(a, extras=[chosen])
            (a / other).unlink()
        (a / "SKILL.md").write_text("modified")
        with self.assertRaisesRegex(e.Stop, "uncommitted"):
            sources.probe(a, extras=[chosen])
        tt.git(a, "add", "SKILL.md")
        with self.assertRaisesRegex(e.Stop, "uncommitted"):
            sources.probe(a, extras=[chosen])
        tt.git(a, "restore", "--source=HEAD", "--worktree", "--staged", "SKILL.md")
        tt.git(a, "add", chosen)
        with self.assertRaisesRegex(e.Stop, "uncommitted"):
            sources.probe(a, extras=[chosen])

    def test_extras_require_ordinary_active_git_and_inventory_membership(self):
        a = self.fx.make()
        plain = self.fx.make("plain", git_repo=False)
        (plain / "one").write_text("one")
        (a / "tracked").write_text("known")
        tt.commit(a)
        (a / ".git/info/exclude").write_text("one\n")
        (a / "one").write_text("one")
        e.init(self.dest)
        for name, path, opts in (
            ("sample", "missing", {}),
            ("sample", "tracked", {}),
            ("plain", "one", {}),
            ("sample", "one", {"ref": "main"}),
            ("sample", "one", {"source": a.as_uri()}),
        ):
            with (
                self.subTest(name=name, path=path, opts=opts),
                self.assertRaises(e.Stop),
            ):
                self.peer(extra=[name + ":" + path], **opts).acquire(name, self.dest)
        tt.git(a, "branch", "pull-skill/shared")
        tt.git(a, "checkout", "-qb", "pull-skill/local")
        tt.git(a, "update-ref", "refs/pull-skill/approved-local", "HEAD")
        with self.assertRaises(e.Stop):
            self.peer(extra=["sample:one"]).acquire("sample", self.dest)

    def test_separate_exact_files_over_local_and_ssh(self):
        a = self.fx.make("cat/sample")
        (a / "assets").mkdir()
        (a / ".git/info/exclude").write_text("assets/\n")
        (a / "run.sh").write_bytes(b"#!/bin/sh\nexit 0\n")
        (a / "run.sh").chmod(0o750)
        (a / "assets/one file").write_bytes(b"asset\n")
        (a / "assets/other").write_bytes(b"\0not selected")
        (a / "assets/link").symlink_to(self.fx.base)
        tip = tt.git(a, "rev-parse", "HEAD")
        index = (a / ".git/index").stat().st_mtime_ns
        for remote in (False, True):
            with self.subTest(remote=remote):
                peer = self.peer(
                    remote=remote, extra=["sample:run.sh", "sample:assets/one file"]
                )
                dst = self.work / str(remote)
                e.init(dst)
                rev, files, _ = peer.acquire("sample", dst)
                self.assertEqual((rev, files), (tip, None))
                self.assertEqual(set(e.tree_files(dst, rev)), {"SKILL.md"})
                self.assertEqual(
                    peer.extras,
                    {
                        "sample": {
                            "run.sh": (True, b"#!/bin/sh\nexit 0\n"),
                            "assets/one file": (False, b"asset\n"),
                        }
                    },
                )
                self.assertEqual(
                    peer.extra_inventory["sample"]["untracked"], ["run.sh"]
                )
                peer.recheck("sample")
        self.assertEqual((a / ".git/index").stat().st_mtime_ns, index)
        self.assertEqual(tt.git(a, "status", "--short"), "?? run.sh")

    def test_rechecks_bytes_modes_and_inventory(self):
        import sources

        a = self.fx.make()
        file = a / "one"
        file.write_text("one")
        file.chmod(0o644)
        (a / ".git/info/exclude").write_text("ignored-*\n")
        e.init(self.dest)
        peer = self.peer(extra=["sample:one"])
        real_fetch = sources.fetch

        def changing_fetch(*args, **kw):
            rev = real_fetch(*args, **kw)
            file.write_text("two")
            return rev

        with (
            patch.object(sources, "fetch", changing_fetch),
            self.assertRaisesRegex(e.Stop, "changed"),
        ):
            peer.acquire("sample", self.dest)
        self.assertFalse(peer.extras)
        self.assertFalse(peer.pins)
        peer.acquire("sample", self.dest)
        for mode in (0o600, 0o755):
            file.chmod(mode)
            with self.subTest(mode=mode), self.assertRaisesRegex(e.Stop, "changed"):
                peer.recheck("sample")
        file.chmod(0o644)
        file.write_text("one")
        with self.assertRaisesRegex(e.Stop, "changed"):
            peer.recheck("sample")
        file.write_text("two")
        (a / "ignored-private").write_text("not selected")
        with self.assertRaisesRegex(e.Stop, "changed"):
            peer.recheck("sample")
        (a / "ignored-private").unlink()
        (a / ".git/info/exclude").write_text("one\n")
        with self.assertRaisesRegex(e.Stop, "changed"):
            peer.recheck("sample")

    def test_special_files_never_reach_tar(self):
        import supplements as s

        a = self.fx.make()
        file = a / "one"
        file.write_text("one")
        os.link(file, a / "hard")
        (a / "link").symlink_to(file)
        os.mkfifo(a / "pipe")
        (a / "dir").mkdir()
        (a / "dir/two").write_text("two")
        (a / "alias").symlink_to(a / "dir")
        (a / "nested").mkdir()
        (a / "nested/child").write_text("child")
        tt.git(a / "nested", "init", "-q", "-b", "main")
        (a / "big").write_bytes(b"a" * 65)
        sentinel = self.fx.base / "tar-invoked"
        shim = self.fx.base / "tar"
        shim.write_text('#!/bin/sh\n: > "$HOME/tar-invoked"\nexit 1\n')
        shim.chmod(0o700)
        with (
            patch.dict(
                os.environ, PATH=str(self.fx.base) + os.pathsep + os.environ["PATH"]
            ),
            patch.object(e, "MAX_SIZE", 64),
        ):
            for remote in (False, True):
                peer = self.peer(remote=remote)
                for path in (
                    "hard",
                    "link",
                    "pipe",
                    "dir",
                    "alias/two",
                    "nested/child",
                    "big",
                    ".git/HEAD",
                    "../bad",
                ):
                    with self.subTest(remote=remote, path=path):
                        with self.assertRaises(e.Stop):
                            s.payload(peer, "sample", [path])
                        called = sentinel.exists()
                        sentinel.unlink(missing_ok=True)
                        self.assertFalse(called)

    def test_payload_rejects_binary_or_credentials_before_exposure(self):
        a = self.fx.make()
        e.init(self.dest)
        for raw in (
            b"left\0right",
            b"bad\xff",
            b"\x01\x02",
            b"password" + b" = synthetic-only",
        ):
            (a / "file").write_bytes(raw)
            peer = self.peer(extra=["sample:file"])
            with self.subTest(raw=raw), self.assertRaises(e.Stop) as caught:
                peer.acquire("sample", self.dest)
            self.assertFalse(peer.extras)
            self.assertNotIn("synthetic-only", str(caught.exception))

    def test_archive_rejects_duplicate_missing_surprise_and_special_modes(self):
        import supplements as s

        def header(path="x", kind=tarfile.REGTYPE, mode=0o644, link=""):
            member = tarfile.TarInfo(path)
            member.type, member.mode, member.linkname = kind, mode, link
            return member.tobuf(tarfile.USTAR_FORMAT)

        end = bytes(1024)
        ordinary = header()
        self.assertEqual(s._unpack(ordinary + end, ["x"])[0], {"x": (False, b"")})
        for i, data in enumerate(
            (
                end,
                ordinary,
                ordinary + ordinary + end,
                header("y") + end,
                ordinary + end + ordinary,
                ordinary + end + b"\0",
                header(mode=0o4755) + end,
                header(link="other") + end,
                header(kind=tarfile.LNKTYPE, link="target") + end,
                header(kind=tarfile.SYMTYPE, link="target") + end,
                header(kind=tarfile.FIFOTYPE) + end,
                header(kind=tarfile.DIRTYPE) + end,
                header(kind=tarfile.CHRTYPE) + end,
                header(kind=tarfile.XHDTYPE) + end,
            )
        ):
            with self.subTest(i=i), self.assertRaises(e.Stop):
                s._unpack(data, ["x"])

    def test_reject_ambiguous_or_oversized_inventory(self):
        import supplements as s

        self.fx.make()
        peer = self.peer()
        oversized = b"".join(str(i).encode() + b"\0" for i in range(2001)) + b"\0"
        for raw in (b"a\0a\0\0", b"a\0\0a\0", b"a\0\0b", oversized):
            with (
                self.subTest(size=len(raw)),
                patch.object(s, "shell", return_value=raw),
                self.assertRaises(e.Stop),
            ):
                s.inventory(peer, "sample")

    def test_no_stale_extras_on_repeat_and_no_manifest_auto_copy(self):
        a = self.fx.make()
        (a / "references").mkdir()
        (a / "references/supplements.json").write_text(
            json.dumps({"schema": 1, "required": ["one"]})
        )
        tt.commit(a)
        (a / ".git/info/exclude").write_text("one\n__pycache__/\n")
        (a / "one").write_text("one")
        e.init(self.dest)
        peer = self.peer(extra=["sample:one"])
        peer.acquire("sample", self.dest)
        self.assertEqual(peer.extras["sample"], {"one": (False, b"one")})
        (a / "__pycache__").mkdir()
        (a / "__pycache__/a.pyc").write_bytes(b"\x00")
        peer.recheck("sample")
        peer.opt.extra = []
        peer.acquire("sample", self.dest)
        self.assertFalse(peer.extras)
        (a / "unexpected").write_text("new")
        with self.assertRaises(e.Stop):
            peer.acquire("sample", self.dest)
        self.assertFalse(peer.pins)

    def test_supplied_skill_directory_cannot_be_a_link(self):
        a = self.fx.make()
        (a / "one").write_text("one")
        alias = self.fx.C / "skills/sample"
        alias.symlink_to(a)
        e.init(self.dest)
        for remote in (False, True):
            with self.subTest(remote=remote), self.assertRaises(e.Stop):
                self.peer(remote=remote, source=alias, extra=["sample:one"]).acquire(
                    "sample", self.dest
                )

    def test_selected_path_cannot_bypass_unsafe_checkout(self):
        a = self.fx.make()
        (a / "one").write_text("one")
        peer = self.peer(extra=["sample:one"])
        e.init(self.dest)
        tt.git(a, "update-index", "--assume-unchanged", "SKILL.md")
        with self.assertRaisesRegex(e.Stop, "hidden index"):
            peer.acquire("sample", self.dest)
        tt.git(a, "update-index", "--no-assume-unchanged", "SKILL.md")
        tt.git(a, "checkout", "--quiet", "--detach")
        with self.assertRaisesRegex(e.Stop, "detached"):
            peer.acquire("sample", self.dest)
        tt.git(a, "tag", "alias")
        tt.git(a, "symbolic-ref", "HEAD", "refs/tags/alias")
        with self.assertRaises(e.Stop):
            peer.acquire("sample", self.dest)
