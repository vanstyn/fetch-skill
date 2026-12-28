"""The file transport sees synthetic working files, not checkout state."""

import json
import os
import tempfile
import unittest
from argparse import Namespace
from contextlib import contextmanager
from pathlib import Path
from textwrap import dedent
from unittest.mock import patch

import test_transfer as fx

# isort: split
import engine as e
import file_peer as fp
import sources


class FilePeer(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="file peer ")
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.A = self.base / "A"
        self.target = self.base / "B/skills"
        self.target.mkdir(parents=True)
        self.env = fx.fixture(self, self.base, self.target.parent)
        self.sample = fx.Transfer.make(self, "cat/sample", git_repo=False)

    def test_inventory_includes_ordinary_files_only(self):
        for name in (".git", "__pycache__", ".venv", "node_modules", ".cache"):
            hidden = self.sample / name
            hidden.mkdir()
            (hidden / ".env").symlink_to(self.base)
            (hidden / ".git").mkdir()
        script = self.sample / "guide tool"
        script.write_bytes(b"data\0")
        script.chmod(0o755)
        (self.sample / ".gitignore").write_text("guide tool")
        self.assertEqual(
            fp.inventory(self.sample),
            {
                "SKILL.md": (False, (self.sample / "SKILL.md").read_bytes()),
                "guide tool": (True, b"data\0"),
                ".gitignore": (False, b"guide tool"),
            },
        )

    def test_refuses_private_names_links_and_oversize_before_open(self):
        outside = self.base / "outside"
        outside.write_text("withheld")
        for bad in (
            ".env",
            ".envrc",
            "id_ecdsa",
            "tokens.json",
            ".env.production",
            "oauth.json",
            "cookies.json",
            "config.yaml",
            "client.pem.bak",
            "client.pem",
            "credentials.json",
            "ghp_" + "x" * 32,
            "redirect",
            "linked",
            "fifo",
            "large",
        ):
            item = self.sample / bad
            if bad == "redirect":
                item.symlink_to(outside)
            elif bad == "linked":
                os.link(outside, item)
            elif bad == "fifo":
                os.mkfifo(item)
            elif bad == "large":
                with item.open("wb") as f:
                    f.truncate(e.MAX_SIZE + 1)
            else:
                item.write_text("withheld")
            with self.subTest(bad=bad), patch.object(os, "open", wraps=os.open) as op:
                with self.assertRaises(e.Stop) as caught:
                    fp.inventory(self.sample)
                self.assertNotIn(bad, str(caught.exception))
                self.assertNotIn(bad, [call.args[0] for call in op.call_args_list])
            item.unlink()

    def test_inventory_blocks_embedded_credentials_and_linked_parents(self):
        redirect = self.base / "redirect"
        redirect.symlink_to(self.A)
        with self.assertRaises(e.Stop):
            fp.inventory(redirect / "skills/cat/sample")
        (self.sample / "notes").write_text("pass" + "word = 'withheld-example'")
        with self.assertRaisesRegex(e.Stop, "sensitive"):
            fp.inventory(self.sample)

    def peer(self, *, history=False, **options):
        args = {
            "name": "sample",
            "source": None if options.get("host") else str(self.A),
            "host": None,
            "user": None,
            "port": None,
            "hermes_home": "~/.hermes",
            "ref": "HEAD",
            "subdir": None,
            "all": False,
            "compare_empty": False,
            "allow_http": False,
            "extra": [],
            "from_library": None,
            "diagnose_enclosing": False,
        }
        args.update(options)
        cls = sources.Peer if history else fp.Peer
        return cls(Namespace(**args), self.base / "scratch", self.target)

    def test_nested_worktree_refused_before_open_even_when_marker_is_last(self):
        folder = self.sample / "scripts/subproject"
        folder.mkdir(parents=True)
        (folder / "notes.txt").write_text("private-working-copy")
        (folder / ".GiT").write_text("gitdir: elsewhere")
        ordinary, history = self.peer(), self.peer(history=True)
        scandir = os.scandir

        @contextmanager
        def marker_last(fd):
            with scandir(fd) as entries:
                yield iter(sorted(entries, key=lambda x: x.name.casefold() == ".git"))

        for read, args in (
            (fp.inventory, (self.sample,)),
            (ordinary.files, ("sample",)),
            (history.acquire, ("sample", history.work)),
        ):
            with (
                self.subTest(read=read),
                patch.object(os, "scandir", marker_last),
                patch.object(os, "open", wraps=os.open) as opened,
            ):
                try:
                    with self.assertRaises(e.Stop):
                        read(*args)
                finally:
                    names = [call.args[0] for call in opened.call_args_list]
                    self.assertNotIn("notes.txt", names)
                    self.assertNotIn(".GiT", names)

    def test_directory_exclusions_keep_required_programs_on_all_transports(self):
        tool = self.sample / "scripts/venv"
        tool.parent.mkdir()
        tool.write_bytes(b"fixture program")
        tool.chmod(0o755)
        manifest = self.sample / "references/supplements.json"
        manifest.parent.mkdir()
        manifest.write_text(json.dumps({"schema": 1, "required": ["scripts/venv"]}))
        (self.sample / "venv").mkdir()
        for name in ("venv/data", ".DS_Store"):
            (self.sample / name).write_text("excluded")
        expected = {
            "SKILL.md": (False, (self.sample / "SKILL.md").read_bytes()),
            "scripts/venv": (True, tool.read_bytes()),
            "references/supplements.json": (False, manifest.read_bytes()),
        }
        with self.subTest(transport="local"):
            self.assertEqual(self.peer().files("sample"), expected)
        fx.git(self.sample, "init", "-qb", "main")
        fx.git(self.sample, "add", "-f", ".")
        fx.git(
            self.sample,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "fixture",
        )
        with self.subTest(transport="git-only"):
            self.assertEqual(
                self.peer(source=self.sample.as_uri()).files("sample"), expected
            )
        wire = self.fake_ssh()
        with self.subTest(transport="ssh"):
            received = self.peer(host="fixture", hermes_home=str(self.A)).files(
                "sample"
            )
            self.assertIn(b"scripts/venv\nfixture program", wire.read_bytes())
            self.assertNotIn(b"excluded", wire.read_bytes())
            self.assertEqual(received, expected)
        with self.subTest(transport="wire decoder"):
            self.assertEqual(
                fp._unpack(b"1 2 scripts/venv\nokend\n"),
                {"scripts/venv": (True, b"ok")},
            )

    def test_working_folders_never_probe_or_require_git(self):
        library = self.A / "skills"
        for folder in (library, self.sample):
            (folder / ".git").write_text("do not inspect")
            # Even lookalike bare repositories are ordinary input directories.
            (folder / "HEAD").write_text("local edits")
            (folder / "objects").mkdir()
        (self.sample / "untracked").write_text("live")
        other = fx.Transfer.make(self, "other", git_repo=False)
        (other / ".env").write_text("not in scope")
        self.env["PATH"] = str(self.base)
        with patch.object(e, "git", side_effect=AssertionError):
            peer = self.peer(source=str(library))
            self.assertEqual(peer.items, {"sample": "cat/sample", "other": "other"})
            self.assertEqual(peer.transport, "local")
            self.assertEqual(peer.files("sample"), fp.inventory(self.sample))
            self.assertIsNone(peer.recheck("sample"))
            (self.sample / "untracked").chmod(0o755)
            with self.assertRaisesRegex(e.Stop, "changed"):
                peer.recheck("sample")
            single = self.peer(source=str(self.sample))
            self.assertTrue(single.single)
            self.assertEqual(single.files("sample")["untracked"], (True, b"live"))
            self.assertFalse(single.work.exists())

    def test_catalog_rejects_redirects_and_guards_scope(self):
        self.assertEqual(self.peer().items, {"sample": "cat/sample"})
        with self.assertRaises(e.Stop):
            self.peer().files("../sample")
        with self.assertRaises(e.Stop):
            self.peer(source=str(self.target), compare_empty=True)
        cat = self.sample.parent
        peer = self.peer()
        peer.files("sample")
        cat.rename(self.base / "original")
        cat.symlink_to(self.base / "original")
        with self.assertRaises(e.Stop):
            peer.recheck("sample")
        with self.assertRaises(e.Stop):
            self.peer()
        with self.assertRaises(e.Stop):
            self.peer(source=str(self.sample))

    def test_compare_empty_library_is_not_an_unreadable_one(self):
        empty = self.base / "empty"
        with self.assertRaises(e.Stop):
            self.peer(source=str(empty), compare_empty=True)
        empty.mkdir()
        self.assertEqual(self.peer(source=str(empty), compare_empty=True).items, {})
        with self.assertRaises(e.Stop):
            self.peer(source=str(empty))

    def test_explicit_file_url_only_reads_committed_subtree_in_scratch(self):
        library = self.A / "skills"
        fx.git(library, "init", "-qb", "main")
        fx.git(library, "add", "cat/sample/SKILL.md")
        fx.git(
            library,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "fixture",
        )
        original = fp.inventory(self.sample)
        (self.sample / "SKILL.md").write_text("working edits")
        (self.sample / "new").touch()
        with patch.object(e, "git", side_effect=AssertionError):
            working = self.peer().files("sample")
            self.assertIn("new", working)
            self.assertEqual(working["SKILL.md"][1], b"working edits")
        with patch.object(e, "commit_identity", side_effect=AssertionError):
            peer = self.peer(source=library.as_uri(), subdir="cat/sample")
            self.assertEqual(peer.transport, "git-only")
            self.assertEqual(peer.files("sample"), original)
            self.assertIsNone(peer.recheck("sample"))
            self.assertTrue(peer.repo.is_relative_to(peer.work))
            self.assertFalse((peer.repo / "SKILL.md").exists())

    def test_bad_locators_and_options_are_not_guessed(self):
        malformed = [
            {"source": ""},
            {"source": " "},
            {"source": "host:../path"},
            {"source": "file:/path"},
            {"source": "file:///one/../two"},
            {"source": "ssh://-bad/home/demo"},
            {"source": "git@peer:-arg/dir"},
            {"source": "git@peer:a/../demo"},
            {"source": "git@peer:foo/bar;id"},
            {"source": "https://name:" + "withheld@example.invalid/repo"},
            {"source": "https://example.invalid/repo?access=withheld"},
            {"source": "http://example.invalid/repo"},
            {"source": "peer:/x/../y"},
            {"source": "peer:/x/.git"},
            {"source": "peer:~/x/%2e%2e"},
            {"source": "peer:/x;id"},
            {"source": "peer:/"},
            {"host": "demo", "hermes_home": None},
            {"host": "-bad"},
            {"host": "demo", "user": "-bad"},
            {"host": "demo", "port": 0},
            {"host": "demo", "hermes_home": "../x"},
            {"source": str(self.A), "host": "demo"},
            {"subdir": "cat/sample"},
            {"ref": "main"},
            {"from_library": "bad"},
            {"extra": ["file"]},
        ]
        with (
            patch.object(e, "git", side_effect=AssertionError),
            patch("subprocess.Popen", side_effect=AssertionError),
        ):
            for options in malformed:
                with self.subTest(options=options):
                    with self.assertRaises(e.Stop) as caught:
                        self.peer(**options)
                    self.assertNotIn("withheld", str(caught.exception))

    def fake_ssh(self):
        # Only our fixture commands on the receiver PATH. Capture exactly what
        # the sender would put on the wire, including on a rejected read.
        self.env["PATH"] = str(self.base)
        sh = self.base / "ssh"
        sh.write_text(
            "#!/bin/sh\nfor last do :; done\n"
            '/bin/sh -c "$last" >"$HOME/wire" || exit 1\n'
            'exec /bin/cat "$HOME/wire"\n'
        )
        sh.chmod(0o700)
        return self.base / "wire"

    def test_history_home_never_selects_the_profile_itself(self):
        self.fake_ssh()
        self.A = self.A.rename(self.base / "profile")
        (self.A / "SKILL.md").write_text("not a skill source")
        opt = self.peer(host="fixture", hermes_home=str(self.A)).opt
        self.env["PATH"] += os.pathsep + os.defpath
        peer = sources.Peer(opt, self.base / "history", self.target)
        self.assertEqual(peer.root, self.A / "skills")
        self.assertFalse(peer.single)
        self.assertEqual(peer.items, {"sample": "cat/sample"})
        forged = b"single\0" + os.fsencode(self.A.parent) + b"\0profile\0"
        with (
            patch.object(sources, "shell", return_value=forged),
            self.assertRaises(e.Stop),
        ):
            sources.Peer(opt, self.base / "history", self.target)

    def test_history_plain_ssh_filters_before_any_bytes_are_sent(self):
        wire = self.fake_ssh()
        peer = self.peer(host="fixture", hermes_home=str(self.A))
        self.env["PATH"] += os.pathsep + os.defpath
        self.assertEqual(
            sources.snapshot_ssh(peer, self.sample), fp.inventory(self.sample)
        )
        (self.sample / ".envrc").write_text("private-shell-data")
        try:
            with self.assertRaises(e.Stop):
                sources.snapshot_ssh(peer, self.sample)
        finally:
            self.assertEqual(len(wire.read_bytes()), 0)

    def test_plain_acquisition_distrusts_stale_probe_at_root_or_ancestor(self):
        wire = self.fake_ssh()
        self.env["PATH"] += os.pathsep + os.defpath
        for options in ({}, {"host": "fixture", "hermes_home": str(self.A)}):
            peer = self.peer(history=True, **options)
            plain = sources.probe(self.sample, peer.ssh)
            self.assertEqual(plain[0], "plain")
            for boundary in self.sample, self.A / "skills":
                with self.subTest(options=options, boundary=boundary.name):
                    marker = boundary / ".git"
                    marker.write_text("gitdir: elsewhere")
                    try:
                        with (
                            patch.object(sources, "probe", return_value=plain),
                            patch.object(os, "open", wraps=os.open) as opened,
                            self.assertRaises(e.Stop),
                        ):
                            peer.acquire("sample", peer.work)
                        self.assertNotIn(
                            "SKILL.md", [call.args[0] for call in opened.call_args_list]
                        )
                        if peer.ssh:
                            self.assertEqual(wire.read_bytes(), b"")
                    finally:
                        marker.unlink()

    def test_boundary_appearing_during_read_invalidates_buffered_snapshot(self):
        folder = self.sample / "references"
        folder.mkdir()
        (folder / "guide").write_text("ordinary")
        read = fp._read

        def change_after_read(fd, name, left):
            result = read(fd, name, left)
            if name == "guide":
                marker.touch()
            return result

        for boundary in folder, self.sample, self.sample.parent:
            with self.subTest(boundary=boundary.name):
                marker = boundary / ".git"
                inventory = fp.inventory if boundary == folder else sources.inventory
                with (
                    patch.object(fp, "_read", change_after_read),
                    self.assertRaises(e.Stop),
                ):
                    inventory(self.sample)
                self.assertTrue(marker.exists())
            marker.unlink()

    def test_new_nested_marker_blocks_recheck_even_with_identical_files(self):
        wire = self.fake_ssh()
        self.env["PATH"] += os.pathsep + os.defpath
        folder = self.sample / "assets"
        folder.mkdir()
        (folder / "notes.txt").write_text("ordinary")
        marker = folder / ".GIT"
        for history in False, True:
            for options in ({}, {"host": "fixture", "hermes_home": str(self.A)}):
                with self.subTest(history=history, options=options):
                    peer = self.peer(history=history, **options)
                    if history:
                        peer.acquire("sample", peer.work)
                    else:
                        peer.files("sample")
                    marker.symlink_to("absent")
                    try:
                        with self.assertRaises(e.Stop):
                            peer.recheck("sample")
                        if peer.ssh:
                            self.assertEqual(wire.read_bytes(), b"")
                    finally:
                        marker.unlink()

    def notice_files(self):
        refs = self.sample / "references"
        folder = refs / "supersedes"
        folder.mkdir(parents=True)
        record = {"schema": 1, "prototype": "former", "replacement": "sample"}
        (refs / "origin.json").write_text(json.dumps(record))
        (folder / "old.json").write_text(json.dumps(dict(record, prototype="old")))
        return refs, folder

    def test_working_notices_check_only_below_the_skill_root(self):
        wire = self.fake_ssh()
        (self.sample.parent / ".git").mkdir()
        (self.sample / ".git").write_text("gitdir: elsewhere")
        refs, folder = self.notice_files()
        for boundary, expected in ((refs, {}), (folder, {"former": ["sample"]})):
            marker = boundary / ".gIt"
            marker.write_text("gitdir: private")
            with self.subTest(boundary=boundary.name):
                with patch.object(fp, "_read", wraps=fp._read) as read:
                    self.assertEqual(self.peer().notices(), expected)
                names = [call.args[1] for call in read.call_args_list]
                self.assertNotIn("old.json", names)
                self.assertEqual("origin.json" in names, boundary == folder)
                ssh = self.peer(host="fixture", hermes_home=str(self.A))
                self.assertEqual(ssh.notices(), expected)
                self.assertNotIn(b"old", wire.read_bytes())
            marker.unlink()

    def test_missing_origin_does_not_expose_new_checkout_to_notice_discovery(self):
        wire = self.fake_ssh()
        self.env["PATH"] += os.pathsep + os.defpath
        refs = self.sample / "references"
        refs.mkdir()
        pending = refs.with_name("pending")
        pending.mkdir()
        old = "private-former"
        (pending / f"{old}.json").write_text(
            json.dumps({"schema": 1, "prototype": old, "replacement": "sample"})
        )
        read, getsource = fp._read, fp.inspect.getsource

        def _read(fd, name, left):
            if name == "origin.json":
                (refs / ".git").write_text("gitdir: elsewhere")
                refs.with_name("pending").rename(refs / "supersedes")
            return read(fd, name, left)

        def sender_source(fn):
            # Run the same interposition inside the isolated fake SSH sender.
            if fn is _read:
                return (
                    getsource(read)
                    + f"\nread = _read\nrefs = Path({str(refs)!r})\n"
                    + dedent(getsource(_read))
                )
            return getsource(fn)

        for history in False, True:
            for options in ({}, {"host": "fixture", "hermes_home": str(self.A)}):
                with self.subTest(history=history, options=options):
                    peer = self.peer(history=history, all=True, name=None, **options)
                    with (
                        patch.object(fp, "_read", _read),
                        patch.object(fp.inspect, "getsource", sender_source),
                    ):
                        result = sources.successors(peer) if history else peer.notices()
                    (refs / ".git").unlink()
                    (refs / "supersedes").rename(pending)
                    if peer.ssh:
                        self.assertEqual(json.loads(wire.read_bytes()), [])
                    self.assertEqual(result, {})

    def test_late_notice_marker_discards_only_the_affected_scope(self):
        refs, folder = self.notice_files()
        read = fp._read

        def mark_after_read(fd, name, left):
            result = read(fd, name, left)
            if name == "old.json":
                marker.symlink_to("missing")
            return result

        both = {"former": ["sample"], "old": ["sample"]}
        for plain in False, True:
            for boundary, expected in (
                (folder, {"former": ["sample"]}),
                (refs, {}),
                (self.sample, {} if plain else both),
                (self.sample.parent, {} if plain else both),
                (self.A, {} if plain else both),
            ):
                with self.subTest(plain=plain, boundary=boundary.name):
                    marker = boundary / ".GiT"
                    peer = self.peer(history=plain, all=True, name=None)
                    with patch.object(fp, "_read", mark_after_read):
                        result = sources.successors(peer) if plain else peer.notices()
                    marker.unlink()
                    self.assertEqual(result, expected)

    def test_notice_directory_replacement_even_with_identical_children(self):
        refs, folder = self.notice_files()
        read = fp._read

        def replace_after_read(fd, name, left):
            result = read(fd, name, left)
            if name == "old.json":
                original = boundary.rename(Path(tmp) / "original")
                boundary.mkdir()
                for child in list(original.iterdir()):
                    child.rename(boundary / child.name)
            return result

        for plain in False, True:
            for boundary in folder, refs, self.sample, self.sample.parent:
                with (
                    self.subTest(plain=plain, boundary=boundary.name),
                    tempfile.TemporaryDirectory(dir=self.base) as tmp,
                    patch.object(fp, "_read", replace_after_read),
                ):
                    result = fp._notices(
                        self.A / "skills", "cat/sample", plain_only=plain
                    )
                    self.assertTrue((Path(tmp) / "original").is_dir())
                    self.assertEqual(
                        result, [["former", "sample"]] if boundary == folder else []
                    )

    def test_ssh_home_requires_library_even_with_profile_descriptor(self):
        wire = self.fake_ssh()
        profile = self.base / "profile"
        profile.mkdir()
        (profile / "SKILL.md").write_text("profile data")
        (profile / "notes").write_text("withheld")
        options = {"host": "fixture", "hermes_home": str(profile)}
        with self.subTest(library="absent"), self.assertRaises(e.Stop):
            self.peer(**options, compare_empty=True)
        with self.subTest(library="present"):
            (self.A / "skills").rename(profile / "skills")
            peer = self.peer(**options)
            self.assertFalse(peer.single)
            self.assertEqual(peer.items, {"sample": "cat/sample"})
            peer.files("sample")
            self.assertNotIn(b"withheld", wire.read_bytes())
        forged = json.dumps([str(profile.parent), True, [profile.name]])
        with (
            patch.object(fp, "_remote", return_value=forged),
            self.assertRaises(e.Stop),
        ):
            self.peer(**options)

    def test_fake_ssh_scoped_and_read_only(self):
        wire = self.fake_ssh()
        for d in (
            self.A / "skills/.git",
            self.sample / ".git",
            self.sample / ".venv",
            fx.Transfer.make(self, "sibling", git_repo=False),
        ):
            d.mkdir(exist_ok=True)
            (d / "unrelated").write_text("withheld-example")
        changes = self.sample / "new guide"
        changes.write_bytes(b"some\0data\n")
        changes.chmod(0o755)
        with patch.object(e, "git", side_effect=AssertionError):
            peer = self.peer(
                host="fixture", user="demo", port=1234, hermes_home=str(self.A)
            )
            self.assertEqual(peer.transport, "ssh")
            self.assertEqual(peer.ssh, [*e.SSH, "-p", "1234", "demo@fixture"])
            self.assertEqual(peer.items, {"sample": "cat/sample", "sibling": "sibling"})
            self.assertNotIn(b"withheld-example", wire.read_bytes())
            self.assertEqual(peer.files("sample"), fp.inventory(self.sample))
            self.assertNotIn(b"withheld-example", wire.read_bytes())
            self.assertIsNone(peer.recheck("sample"))
            changes.write_bytes(b"changed")
            with self.assertRaisesRegex(e.Stop, "changed"):
                peer.recheck("sample")
            direct = self.peer(
                source="demo@fixture:~/" + str(self.sample.relative_to(self.A.parent))
            )
            self.assertTrue(direct.single)
            self.assertEqual(direct.files("sample")["new guide"], (True, b"changed"))

    def test_fake_ssh_withholds_private_files_before_transfer(self):
        wire = self.fake_ssh()
        peer = self.peer(source="fixture:" + str(self.sample))
        for name, contents in (
            (".env", "withheld"),
            (".envrc", "withheld"),
            ("notes", "pass" + "word = 'withheld-example'"),
            (
                "setup.sh",
                "#!/bin/sh\n  export\tSERVICE_" + "API_KEY" + "=withheld-example\n",
            ),
            ("shortcut", None),
        ):
            with self.subTest(name=name):
                item = self.sample / name
                if contents is None:
                    item.symlink_to(self.sample / "SKILL.md")
                else:
                    item.write_text(contents)
                try:
                    with self.assertRaises(e.Stop) as caught:
                        peer.files("sample")
                    self.assertNotIn("withheld", str(caught.exception))
                finally:
                    item.unlink()
                    self.assertEqual(wire.read_bytes(), b"")
        link = self.base / "shortcut"
        link.symlink_to(self.A)
        with self.assertRaises(e.Stop):
            self.peer(host="fixture", hermes_home=str(link))

    def test_notices_read_only_small_registry_records_and_send_names(self):
        wire = self.fake_ssh()
        for name in ("cat/sample", "other"):
            path = (
                self.sample
                if name == "cat/sample"
                else fx.Transfer.make(self, name, git_repo=False)
            )
            notices = path / "references/supersedes"
            notices.mkdir(parents=True)
            (path / ".git").mkdir()
            (path / "references/notes").write_text("not a notice")
            record = {
                "schema": 1,
                "prototype": "old",
                "replacement": path.name,
                "reason": "withheld-example",
            }
            (notices / "old.json").write_text(json.dumps(record))
            (notices / "different.json").write_text(
                json.dumps(dict(record, prototype="mismatch"))
            )
            (notices / "_bad.json").write_text("malformed")
            (notices / "oversize.json").write_text(
                json.dumps(dict(record, prototype="oversize")).ljust(16384)
            )
            (notices / "shortcut.json").symlink_to(self.base)
            (path / "references/origin.json").write_text(
                json.dumps(dict(record, prototype="former"))
            )
        with patch.object(e, "git", side_effect=AssertionError):
            for options in ({}, {"host": "fixture", "hermes_home": str(self.A)}):
                with self.subTest(options=options):
                    peer = self.peer(name=None, all=True, **options)
                    self.assertEqual(
                        peer.notices(),
                        {"old": ["other", "sample"], "former": ["other", "sample"]},
                    )
                    if peer.ssh:
                        self.assertNotIn(b"withheld-example", wire.read_bytes())
                        self.assertNotIn(b"not a notice", wire.read_bytes())
            self.assertEqual(self.peer(source=str(self.sample)).notices(), {})

    def test_empty_receiver_and_compare_without_legacy_flags(self):
        import sys

        import compare_skill

        with patch.object(sys, "argv", ["compare", "sample", "--source", str(self.A)]):
            opt = compare_skill.options()
        peer = fp.Peer(opt, self.base, self.target)
        self.assertIn("sample", peer.items)
        self.assertEqual(fp.inventory(self.target), {})
        (self.sample / "SKILL.md").unlink()
        with self.assertRaises(e.Stop):
            peer.files("sample")

    def test_ssh_response_cannot_redirect_selection_or_inject_entries(self):
        self.fake_ssh()
        for payload in (
            ["/unrelated", False, ["sample"]],
            ["/scope", False, ["../sample"]],
            ["/scope", False, ["sample", "cat/sample"]],
            ["/scope", False, ["ghp_" + "x" * 32]],
            ["/scope", True, ["cat/sample"]],
        ):
            with (
                self.subTest(payload=payload),
                patch.object(fp, "_remote", return_value=json.dumps(payload)),
                self.assertRaises(e.Stop),
            ):
                self.peer(source="fixture:/scope")
        peer = self.peer(source="fixture:" + str(self.sample))
        first = b"0 2 SKILL.md\nok"
        for extra in (
            first,
            b"0 0 ../x\n",
            b"0 0 .git/config\n",
            b"0 0 .venv/data\n",
            b"0 0 .env\n",
            b"0 0 \xff\n",
            b"0 0 A/x\n0 0 a/y\n",
            b"0 42 bad\n",
            b"end\nextra",
        ):
            with (
                self.subTest(extra=extra),
                patch.object(fp, "_remote", return_value=first + extra + b"end\n"),
                self.assertRaises(e.Stop),
            ):
                peer.files("sample")

    def test_repository_transport_never_uses_redirected_scratch(self):
        (self.base / "scratch").symlink_to(self.A)
        with (
            patch.object(e, "init", side_effect=AssertionError),
            self.assertRaises(e.Stop),
        ):
            self.peer(source=self.sample.as_uri())

    def test_repository_locator_rejects_sensitive_path_before_blob_read(self):
        p = self.sample
        fx.git(p, "init", "-qb", "main")
        (p / "credentials.json").write_text("not for transfer")
        fx.git(p, "add", "SKILL.md", "credentials.json")
        fx.git(
            p,
            "-c",
            "user.name=Fixture",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "fixture",
        )
        peer = self.peer(source=p.as_uri())
        with (
            patch.object(e, "tree_files", side_effect=AssertionError),
            self.assertRaisesRegex(e.Stop, "sensitive"),
        ):
            peer.files("sample")

    def test_legacy_acquisition_is_not_a_back_door_into_checkout_probes(self):
        peer = self.peer()
        with (
            patch.object(fp.sources, "probe", side_effect=AssertionError),
            self.assertRaises(e.Stop),
        ):
            peer.acquire("sample", self.base)
