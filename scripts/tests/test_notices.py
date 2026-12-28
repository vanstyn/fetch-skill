"""Notice discovery must not expose local/private overlays while comparing."""

import json
import unittest
from types import SimpleNamespace

import test_transfer as fixtures

# isort: split
import sources


class Notices(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.Transfer()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.d = self.fx.make("category/current")
        self.origin = self.d / "references/origin.json"
        self.origin.parent.mkdir()
        self.peer = SimpleNamespace(
            single=False,
            bundle=None,
            root=self.fx.A / "skills",
            ssh=[],
            items={"current": "category/current"},
            opt=SimpleNamespace(all=False),
        )

    def write(self, old):
        self.origin.write_text(
            json.dumps({"schema": 1, "prototype": old, "replacement": "current"})
        )

    def test_bundle_exchange_ref_is_the_fetched_ref(self):
        def check(requested, effective, work):
            opt = SimpleNamespace(
                source=self.d.as_uri(), host=None, ref=requested, subdir=None
            )
            peer = sources.Peer(opt, self.fx.base / work, self.fx.B / "skills")
            self.assertEqual(peer.rev, fixtures.git(self.d, "rev-parse", effective))
            self.assertEqual(getattr(peer, "exchange_ref", None), effective)

        with self.subTest(source="ordinary"):
            check("refs/heads/main", "refs/heads/main", "ordinary")
        fixtures.git(self.d, "branch", "pull-skill/shared")
        fixtures.git(self.d, "checkout", "-qb", "pull-skill/local")
        self.write("local-only")
        fixtures.commit(self.d)
        with self.subTest(source="managed"):
            check("HEAD", sources.SHARED, "managed")

    def test_untracked_and_ignored_notices_not_advertised(self):
        self.write("not-shared")
        self.assertEqual(sources.successors(self.peer), {})
        (self.d / ".git/info/exclude").write_text("references/origin.json\n")
        self.assertEqual(sources.successors(self.peer), {})

    def test_dirty_private_and_deleted_local_notices_use_exchange_tip(self):
        self.write("shared")
        fixtures.commit(self.d)
        self.write("unfinished")
        self.assertEqual(sources.successors(self.peer), {"shared": ["current"]})
        fixtures.git(self.d, "branch", "pull-skill/shared")
        fixtures.git(self.d, "checkout", "-qb", "pull-skill/local")
        self.write("private")
        tip = fixtures.commit(self.d)
        fixtures.git(self.d, "update-ref", "refs/pull-skill/approved-local", tip)
        self.assertEqual(sources.successors(self.peer), {"shared": ["current"]})
        self.origin.unlink()
        self.assertEqual(sources.successors(self.peer), {"shared": ["current"]})

    def test_named_request_does_not_read_unversioned_siblings(self):
        other = self.fx.make("other", git_repo=False)
        self.peer.items["other"] = "other"
        (other / "references").mkdir()
        (other / "references/origin.json").write_text(
            json.dumps({"schema": 1, "prototype": "old", "replacement": "other"})
        )
        self.assertEqual(sources.successors(self.peer), {})
        self.peer.opt.all = True
        self.assertEqual(sources.successors(self.peer), {"old": ["other"]})

    def test_bulk_ssh_uses_only_exchange_tips_and_valid_plain_identifiers(self):
        self.write("shared")
        fixtures.commit(self.d)
        self.write("uncommitted")
        plain = self.fx.make("plain", git_repo=False)
        self.peer.items["plain"] = "plain"
        refs = plain / "references"
        (refs / "supersedes").mkdir(parents=True)
        record = {
            "schema": 1,
            "prototype": "former",
            "replacement": "plain",
            "note": "withheld",
        }
        (refs / "origin.json").write_text(json.dumps(record))
        (refs / "supersedes/other.json").write_text(
            json.dumps(dict(record, prototype="mismatch"))
        )
        (refs / "notes").write_text("unrelated")
        (plain / ".envrc").write_text("unrelated")
        ssh = self.fx.base / "ssh"
        ssh.write_text(
            '#!/bin/sh\nfor last do :; done\n/bin/sh -c "$last" | tee -a "$HOME/wire"\n'
        )
        ssh.chmod(0o700)
        self.peer.ssh = [str(ssh), "fixture"]
        wire = self.fx.base / "wire"
        for state in ("dirty", "managed"):
            if state == "managed":
                fixtures.git(self.d, "branch", "pull-skill/shared")
                fixtures.git(self.d, "checkout", "-qb", "pull-skill/local")
                self.write("local-only")
                fixtures.commit(self.d)
            for bulk in False, True:
                with self.subTest(state=state, bulk=bulk):
                    wire.write_bytes(b"")
                    self.peer.opt.all = bulk
                    hints = {"shared": ["current"]}
                    if bulk:
                        hints["former"] = ["plain"]
                    self.assertEqual(sources.successors(self.peer), hints)
                    response = wire.read_bytes()
                    self.assertEqual(b"former" in response, bulk)
                    for text in (
                        b"uncommitted",
                        b"local-only",
                        b"withheld",
                        b"mismatch",
                        b"unrelated",
                    ):
                        self.assertFalse(
                            text in response, "sent private or unvalidated data"
                        )

    def test_plain_history_does_not_open_notices_inside_a_worktree(self):
        from unittest.mock import patch

        import file_peer

        plain = self.fx.make("plain", git_repo=False)
        self.peer.items = {"plain": "plain"}
        self.peer.opt.all = True
        refs = plain / "references"
        folder = refs / "supersedes"
        folder.mkdir(parents=True)
        (folder / "old.json").write_text(
            json.dumps({"schema": 1, "prototype": "old", "replacement": "plain"})
        )
        for boundary in plain, refs, folder:
            with self.subTest(boundary=boundary.name):
                marker = boundary / ".git"
                # A linked worktree may have a file, not a .git directory.
                marker.write_text("gitdir: private")
                try:
                    with patch.object(
                        file_peer, "_read", wraps=file_peer._read
                    ) as read:
                        self.assertEqual(sources.successors(self.peer), {})
                    self.assertNotIn(
                        "old.json", [call.args[1] for call in read.call_args_list]
                    )
                finally:
                    marker.unlink()

    def test_all_skips_enclosed_notices_before_sending(self):
        self.write("shared")
        fixtures.commit(self.d)
        self.peer.opt.all = True
        for rel in ("group/nested", "other"):
            with self.subTest(rel=rel):
                other = self.fx.make(rel, git_repo=False)
                fixtures.git(other.parent, "init", "-q", "-b", "main")
                (other.parent / ".git/info/exclude").write_text("references/\n")
                (other / "references").mkdir()
                (other / "references/origin.json").write_text(
                    json.dumps(
                        {
                            "schema": 1,
                            "prototype": "withheld",
                            "replacement": other.name,
                        }
                    )
                )
                self.peer.items = {other.name: rel, "current": "category/current"}
                raw = sources.shell(
                    sources.NOTICES,
                    self.peer.root,
                    "library",
                    *self.peer.items.values(),
                )
                self.assertNotIn(b"withheld", raw)
                self.assertEqual(sources.successors(self.peer), {"shared": ["current"]})

    def test_failed_tree_listing_does_not_send_partial_results(self):
        self.write("partial")
        fixtures.commit(self.d)
        script = (
            r"""
git(){
  command git "$@" || return $?
  case " $* " in *" ls-tree "*) return 1;; esac
}
"""
            + sources.NOTICES
        )
        raw = sources.shell(script, self.peer.root, "library", "category/current")
        self.assertEqual(raw, b"")

    def test_all_skips_non_notice_names_before_sending(self):
        plain = self.fx.make("other", git_repo=False)
        folder = plain / "references/supersedes"
        folder.mkdir(parents=True)
        self.peer.items["other"] = "other"
        self.peer.opt.all = True
        for stem in ("old.backup", "_old", "-old", "a" * 65, "old.json\nextra"):
            (folder / (stem + ".json")).write_text("not a notice")
        (folder / "old-name.json").write_text(
            json.dumps({"schema": 1, "prototype": "old-name", "replacement": "other"})
        )
        with self.subTest(check="sender"):
            raw = sources.shell(sources.NOTICES, self.peer.root, "library", "other")
            self.assertNotIn(b"not a notice", raw)
        self.assertEqual(sources.successors(self.peer), {"old-name": ["other"]})
