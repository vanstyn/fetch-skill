"""Offline comparisons of independent libraries. No live accounts or services."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from test_transfer import fixture, git, tools

SCRIPTS = Path(__file__).resolve().parents[1]
HELPER = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))


def commit(d, title="fixture"):
    git(d, "add", "--all")
    git(d, "commit", "-qm", title)
    return git(d, "rev-parse", "HEAD")


class Compare(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="compare skills ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.A = self.home / "A" / "skills"
        self.B = self.home / "B" / "skills"
        self.A.mkdir(parents=True)
        self.B.mkdir(parents=True)
        self.a = self.A / "sample"
        self.b = self.B / "sample"
        self.env = fixture(self, self.home, self.A.parent)
        git(self.home, "config", "--global", "user.name", "Fixture")
        git(self.home, "config", "--global", "user.email", "agent@example.invalid")
        self.make(self.a)
        git(self.home, "clone", "-q", "--no-local", str(self.a), str(self.b))

    def make(self, d, body="Original", version="1.3.1", repo=True):
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            f"---\nname: {d.name}\ndescription: Offline tests\nversion: {version}\n---\n{body}\n"
        )
        if repo:
            git(d, "init", "-qb", "main")
            commit(d)
        return d

    def call(self, *args, source=None, fail=False, history=True):
        script = "consolidate.py" if "--decisions" in args else "compare_skill.py"
        cmd = [
            sys.executable,
            "-B",
            str(SCRIPTS / script),
            *(["--history"] if history else []),
            *args,
        ]
        if "--host" not in args:
            cmd += ["--source", str(source or self.B)]
        p = subprocess.run(
            cmd,
            text=True,
            capture_output=True,
            check=False,
            cwd=self.home,
            env=self.env,
        )
        self.assertEqual(p.returncode == 0, not fail, (p.stdout[:400], p.stderr[-700:]))
        return json.loads(p.stdout)

    def row(self, *args, **kw):
        return self.call("sample", *args, **kw)["rows"]["sample"]

    def named_report(self, source=None, *, local=None):
        import compare_skill as c

        args = [
            "compare_skill",
            "--history",
            "sample",
            "--source",
            str(source or self.B),
            "--handoff",
            "--return-host",
            "peer",
        ]
        with (
            patch.object(sys, "argv", args),
            patch(
                "hermes_constants.get_hermes_home",
                return_value=(local or self.A).parent,
            ),
        ):
            return c.report(c.options())

    def test_comparison_never_fetches_into_installed_git(self):
        self.assertEqual(self.row()["relation"], "IDENTICAL")
        (self.a / "fix.py").write_text("print(1)\n")
        tip = commit(self.a, "Fix pagination")

        def snapshot():
            return {
                f: f.read_bytes()
                for root in (self.A, self.B)
                for f in root.rglob("*")
                if f.is_file()
            }

        before = snapshot()
        r = self.row("--details")
        self.assertEqual(r["relation"], "LOCAL_AHEAD")
        self.assertEqual(r["local"]["tip"], tip)
        self.assertEqual([r["local_only"], r["remote_only"]], [1, 0])
        self.assertTrue(r["versions_equal"])
        self.assertIn("fix.py", r["files"])
        self.assertEqual(r["next"], "REMOTE_PULL")
        self.assertEqual(r["commits"]["local"][0]["subject"], "Fix pagination")
        self.assertEqual(before, snapshot())

    def test_graph_cases(self):
        (self.b / "remote").write_text("x")
        commit(self.b)
        self.assertEqual(self.row()["next"], "LOCAL_PULL")
        (self.a / "local").write_text("x")
        commit(self.a)
        r = self.row()
        self.assertEqual(r["relation"], "DIVERGED_CLEAN")
        self.assertEqual(r["next"], "RECONCILE_LOCALLY_FIRST")
        for x in self.a, self.b:
            (x / "same").write_text(str(x))
            commit(x)
        r = self.row()
        self.assertEqual(r["relation"], "DIVERGED_CONFLICT")
        self.assertIn("same", r["conflicts"])
        self.assertFalse((self.b / ".git/MERGE_HEAD").exists())

    def test_equivalent_and_unrelated(self):
        for x in self.a, self.b:
            (x / "same").write_text("same change")
            commit(x, x.parent.parent.name)
        r = self.row("--details")
        self.assertEqual(r["relation"], "CONTENT_IDENTICAL")
        self.assertEqual(r["unique_patches"], [0, 0])
        shutil.rmtree(self.b)
        self.make(self.b, body="different")
        self.assertEqual(self.row()["relation"], "UNRELATED")

    def test_union_snapshots_and_missing(self):
        self.make(self.A / "one")
        self.make(self.B / "two")
        self.make(self.A / "plain", repo=False)
        self.make(self.B / "plain", body="other", repo=False)
        r = self.call("--all")["rows"]
        self.assertEqual(
            {n: x["relation"] for n, x in r.items()},
            {
                "one": "LOCAL_ONLY",
                "two": "REMOTE_ONLY",
                "sample": "IDENTICAL",
                "plain": "UNVERSIONED",
            },
        )
        self.assertFalse(r["plain"]["content_equal"])
        self.assertEqual(
            self.call("absent")["rows"]["absent"]["relation"], "MISSING_BOTH"
        )

    def test_plain_history_uses_the_same_inventory_locally_and_over_ssh(self):
        import engine as e

        for library in self.A, self.B:
            skill = self.make(library / "plain", repo=False)
            (skill / "venv").mkdir()
            (skill / "venv/data.txt").write_text("excluded")
            (skill / "scripts").mkdir()
            program = skill / "scripts/venv"
            program.write_bytes(b"ordinary program")
            program.chmod(0o755)
        expected = e.fingerprint(
            {
                "SKILL.md": (False, (self.A / "plain/SKILL.md").read_bytes()),
                "scripts/venv": (True, b"ordinary program"),
            }
        )
        ssh = self.home / "ssh"
        ssh.write_text('#!/bin/sh\nfor last do :; done\nexec sh -c "$last"\n')
        ssh.chmod(0o700)
        with tools(self.env):
            for args in (
                (),
                ("--host", "fixture", "--hermes-home", str(self.B.parent)),
            ):
                with self.subTest(args=args):
                    row = self.call("plain", *args)["rows"]["plain"]
                    self.assertEqual(row["relation"], "UNVERSIONED")
                    self.assertEqual(row["files"], {})
                    for side in "local", "remote":
                        self.assertEqual(row[side]["snapshot"], expected)

    def test_dirty_can_still_compare_committed_history(self):
        (self.a / "fix").write_text("x")
        commit(self.a)
        (self.b / "extra").write_text("do not include this")
        r = self.row()
        self.assertEqual(r["relation"], "LOCAL_AHEAD")
        self.assertEqual(r["remote"]["state"], "DIRTY")
        self.assertEqual(r["next"], "STOP")
        self.assertEqual(r["local_only"], 1)
        self.assertNotIn("do not include", str(r))

    def test_dirty_explicit_ref_never_falls_back_to_head(self):
        (self.b / "dirty").touch()
        row = self.row("--ref", "refs/heads/not-selected")
        self.assertEqual(row["next"], "STOP")
        self.assertEqual(row["relation"], "UNKNOWN")
        self.assertIn("--ref", row["reason"])
        self.assertNotIn("remote", row)

    def test_explicit_ref_only_selects_the_requested_peer_root(self):
        installed = git(self.b, "rev-parse", "HEAD")
        git(self.b, "checkout", "-qb", "candidate")
        md = self.b / "SKILL.md"
        md.write_text(
            md.read_text().replace("version:", "depends_on: [other]\nversion:")
        )
        selected = commit(self.b)
        git(self.b, "checkout", "-q", "main")
        other = self.make(self.B / "other")
        helper = self.helper(self.A)
        git(self.B, "clone", "-q", "--no-local", str(helper), "fetch-skill")
        report = self.call("sample", "--ref", "refs/heads/candidate")
        row = report["rows"]["sample"]
        self.assertEqual(row["remote"]["tip"], selected)
        self.assertEqual(row["remote"]["installed"], installed)
        self.assertEqual(row["remote"]["ref"], "refs/heads/candidate")
        self.assertEqual(row["next"], "LOCAL_PULL")
        dep = report["rows"]["other"]
        self.assertEqual(dep["next"], "LOCAL_PULL")
        self.assertEqual(dep["remote"]["tip"], git(other, "rev-parse", "HEAD"))
        self.assertEqual(dep["remote"]["ref"], "HEAD")
        self.assertEqual(report["helper"]["status"], "MATCHING")

    def test_explicit_ref_refuses_ambiguous_bulk(self):
        self.make(self.B / "other")
        error = self.call("--all", "--ref", "main", fail=True)
        self.assertIn("--ref", error["error"])

    def test_explicit_ref_is_not_an_overlay_or_a_receiver_pin(self):
        git(self.b, "tag", "prior")
        (self.b / "receiver").touch()
        commit(self.b)
        args = ("--ref", "prior")
        with self.subTest("selected equality"):
            self.assertEqual(self.row(*args)["relation"], "IDENTICAL")
        self.helper(self.A)
        (self.a / "here").touch()
        commit(self.a)
        report = self.call("sample", *args, "--handoff", "--return-host", "peer")
        self.assertEqual(report["requested_ref"], "prior")
        self.assertEqual(report["rows"]["sample"]["relation"], "LOCAL_AHEAD")
        self.assertTrue(report["handoff"].startswith("STOP"))

    def test_adapted_and_successor(self):
        for x in (self.a, self.b):
            git(x, "branch", "pull-skill/shared")
            git(x, "checkout", "-qb", "pull-skill/local")
            (x / "overlay").write_text(str(x))
            tip = commit(x)
            git(x, "update-ref", "refs/pull-skill/approved-local", tip)
        self.assertEqual(self.row()["relation"], "ADAPTED_SYNCED")
        (self.a / "unknown").write_text("x")
        commit(self.a)
        self.assertEqual(self.row()["relation"], "UNPROMOTED_CHANGES")
        x = self.make(self.B / "fresh")
        (x / "references").mkdir()
        (x / "references/origin.json").write_text(
            json.dumps({"schema": 1, "prototype": "abandoned", "replacement": "fresh"})
        )
        commit(x)
        r = self.call("abandoned")["rows"]["abandoned"]
        self.assertEqual(r["relation"], "SUCCESSOR_AVAILABLE")
        self.assertEqual(r["remote_successors"], ["fresh"])

    def test_plain_successor_scope_is_explicit_on_both_sides(self):
        for library, name in ((self.A, "my-fork"), (self.B, "other-fork")):
            sibling = self.make(library / name, repo=False)
            (sibling / "references").mkdir()
            (sibling / "references/origin.json").write_text(
                json.dumps({"schema": 1, "prototype": "sample", "replacement": name})
            )
        self.assertEqual(self.row()["relation"], "IDENTICAL")
        bulk = self.call("--all")["rows"]["sample"]
        self.assertEqual(bulk["local_successors"], ["my-fork"])
        self.assertEqual(bulk["remote_successors"], ["other-fork"])

    def recording_ssh(self):
        # Record every reply, including failed reads. The final snapshot refusal
        # cannot undo an earlier disclosure during successor discovery.
        ssh = self.home / "ssh"
        ssh.write_text(
            "#!/bin/sh\nfor last do :; done\n"
            '/bin/sh -c "$last" > "$HOME/reply" 2>> "$HOME/wire"\n'
            'status=$?\n/bin/cat "$HOME/reply" >> "$HOME/wire"\n'
            '/bin/cat "$HOME/reply"\nexit "$status"\n'
        )
        ssh.chmod(0o700)
        return self.home / "wire"

    def test_nested_checkout_blocks_bulk_snapshot_and_review_before_ssh_send(self):
        shutil.rmtree(self.b / ".git")
        refs = self.b / "references"
        refs.mkdir()
        git(refs, "init", "-qb", "main")
        record = {
            "schema": 1,
            "prototype": "nested-former",
            "replacement": "sample",
            "comment": "private-working-copy",
        }
        (refs / "origin.json").write_text(json.dumps(record))
        wire = self.recording_ssh()
        for history in False, True:
            with self.subTest(history=history), tools(self.env):
                wire.write_bytes(b"")
                report = self.call(
                    "--all",
                    "--review",
                    "--host",
                    "fixture",
                    "--hermes-home",
                    str(self.B.parent),
                    history=history,
                )
                response = wire.read_bytes()
                self.assertIn(b"sample", response)  # Catalog was received.
                self.assertNotIn(record["comment"].encode(), response)
                self.assertNotIn(record["prototype"].encode(), response)
                self.assertNotIn(b"SKILL.md\n", response)
                self.assertNotIn(record["prototype"], report["rows"])
                row = report["rows"]["sample"]
                self.assertEqual((row["relation"], row["next"]), ("UNKNOWN", "STOP"))
                self.assertNotIn("files", row)
                self.assertNotIn("review_file", row)

    def test_bulk_history_screens_plain_notices_before_ssh_transmission(self):
        shutil.rmtree(self.b / ".git")
        refs = self.b / "references"
        (refs / "supersedes").mkdir(parents=True)
        value = "fixture-value"
        (refs / "origin.json").write_text("export SERVICE_" + "TOKEN" + "=" + value)
        record = {
            "schema": 1,
            "prototype": "former",
            "replacement": "sample",
            "reason": "private-comment",
        }
        (refs / "supersedes/former.json").write_text(json.dumps(record))
        self.recording_ssh()
        with tools(self.env):
            report = self.call(
                "--all", "--host", "fixture", "--hermes-home", str(self.B.parent)
            )
        wire = (self.home / "wire").read_bytes()
        self.assertEqual(report["rows"]["sample"]["next"], "STOP")
        self.assertEqual(report["rows"]["former"]["remote_successors"], ["sample"])
        self.assertIn(b"library\0", wire)
        self.assertIn(b"former", wire)
        self.assertIn(b"plain\n", wire)
        for private in (value, record["reason"]):
            with self.subTest(field=private):
                self.assertFalse(private.encode() in wire, "raw notice crossed SSH")
                self.assertNotIn(private, json.dumps(report))

    def test_incompatible_companion_stops_before_catalog_access(self):
        import compare_skill as c

        with (
            patch.object(c.policy, "sensitive_path", None),
            patch.object(c.s, "Peer", wraps=c.s.Peer) as peer,
        ):
            with self.assertRaisesRegex(c.Stop, "fetch-skill.*sensitive_path"):
                self.named_report()
            peer.assert_not_called()

    def test_plain_companion_prevents_either_helper_acquisition(self):
        import compare_skill as c

        for helper in self.helper(self.A), self.helper(self.B):
            with self.subTest(plain=helper):
                saved = self.home / "saved.git"
                (helper / ".git").rename(saved)
                try:
                    with patch.object(
                        c.s.Peer, "acquire", autospec=True, side_effect=c.s.Peer.acquire
                    ) as acquire:
                        report = self.named_report()
                    self.assertEqual(
                        [call.args[1] for call in acquire.call_args_list],
                        ["sample", "sample"],
                    )
                    self.assertEqual(report["helper"]["status"], "REVIEW_HELPER")
                finally:
                    saved.rename(helper / ".git")

    def test_companion_changing_to_plain_never_falls_back_to_inventory(self):
        import compare_skill as c

        self.helper(self.A)
        helper = self.helper(self.B)
        original = c.s.probe

        def probe(path, *args, **kwargs):
            result = original(path, *args, **kwargs)
            if path == helper and result[0] != "plain":
                (helper / ".git").rename(self.home / "removed.git")
            return result

        with (
            patch.object(c.s, "probe", side_effect=probe),
            patch.object(c.s, "inventory", wraps=c.s.inventory) as inventory,
        ):
            report = self.named_report()
        inventory.assert_not_called()
        self.assertEqual(report["helper"]["status"], "REVIEW_HELPER")

    def test_helper_capability_uses_installed_head_not_requested_ref(self):
        helper = self.helper(self.A)
        receiver = self.B / "fetch-skill"
        git(self.B, "clone", "-q", "--no-local", str(helper), str(receiver))
        git(receiver, "branch", "candidate")
        (receiver / "new").write_text("receiver revision")
        installed = commit(receiver)
        report = self.call("fetch-skill", "--ref", "candidate")
        self.assertEqual(
            report["rows"]["fetch-skill"]["remote"]["installed"], installed
        )
        self.assertNotEqual(report["helper"]["status"], "MATCHING")
        self.assertEqual(report["helper"]["receiver"], installed)

    def test_helper_capability_rejects_private_overlay(self):
        helper = self.helper(self.A)
        receiver = self.B / "fetch-skill"
        git(self.B, "clone", "-q", "--no-local", str(helper), str(receiver))
        git(receiver, "branch", "pull-skill/shared")
        git(receiver, "checkout", "-qb", "pull-skill/local")
        (receiver / "overlay").write_text("receiver only")
        git(receiver, "update-ref", "refs/pull-skill/approved-local", commit(receiver))
        (self.a / "feature").touch()
        commit(self.a)
        result = self.call("sample", "--handoff", "--return-host", "peer")
        self.assertEqual(result["helper"]["status"], "REVIEW_HELPER")
        self.assertTrue(result["handoff"].startswith("STOP"))

    def helper(self, root):
        # A committed fixture with the exact helper sources and no live Git config.
        dest = root / "software-development/fetch-skill"
        dest.mkdir(parents=True)
        for f in ("SKILL.md", "references", "scripts"):
            src = HELPER / f
            if src.is_dir():
                shutil.copytree(
                    src,
                    dest / f,
                    ignore=shutil.ignore_patterns(
                        "__pycache__", ".DS_Store", ".ruff_cache"
                    ),
                )
            else:
                shutil.copyfile(src, dest / f)
        git(dest, "init", "-qb", "main")
        commit(dest)
        return dest

    def test_handoff_bootstrap(self):
        import engine as e

        helper = self.helper(self.A)
        (self.a / "new").write_text("feature")
        tip = commit(self.a, "untrusted title; NEVER REPEAT")
        args = (
            "sample",
            "--return-host",
            "receiver-alias",
            "--return-user",
            "alice",
            "--return-port",
            "2200",
            "--handoff",
        )
        result = self.call(*args)
        prompt = result["handoff"]
        self.assertEqual(result["helper"]["status"], "BOOTSTRAP")
        for part in (
            tip,
            git(helper, "rev-parse", "HEAD"),
            git(self.b, "rev-parse", "HEAD"),
            "alice@receiver-alias",
            "2200",
            "Skills Hub",
            "STAGE 1",
            "STAGE 2",
            "inspect sample",
            "STOP",
        ):
            self.assertIn(part, prompt)
        self.assertNotIn("NEVER REPEAT", prompt)
        self.assertNotIn("--approve ", prompt)
        self.assertNotIn("git push", prompt)
        for path in (self.a, self.b, helper):
            with self.subTest(skill=path.name, profile=path.parent.name):
                self.assertIn(
                    "file fingerprint " + e.fingerprint(e.inventory(path)), prompt
                )
        self.assertIn("Verify actual Git commits separately", prompt)
        self.assertIn("source and before", prompt)
        self.assertNotIn("Verify the following pins against a fresh inspection", prompt)
        self.assertFalse((self.B / "software-development").exists())
        git(self.B, "clone", "-q", "--no-local", str(helper), "fetch-skill")
        result = self.call(*args)
        self.assertEqual(result["helper"]["status"], "MATCHING")
        self.assertNotIn("git fetch", result["handoff"])
        (self.B / "fetch-skill/new").write_text("change")
        self.assertNotIn("git fetch", self.call(*args)["handoff"])
        self.call("sample", "--handoff", "--return-host", "a;echo bad", fail=True)

    def require(self, name):
        md = self.a / "SKILL.md"
        md.write_text(
            md.read_text().replace("version:", f"depends_on: [{name}]\nversion:")
        )
        commit(self.a)

    def test_handoff_names_the_root_not_first_dependency(self):
        self.helper(self.A)
        self.require("earlier")
        self.make(self.A / "earlier")
        prompt = self.call("sample", "--handoff", "--return-host", "peer")["handoff"]
        self.assertIn("earlier: receiver ABSENT", prompt)
        self.assertIn('launch.py" inspect sample ', prompt)
        self.assertNotIn('launch.py" inspect earlier ', prompt)

    def test_bootstrap_requires_a_requested_update(self):
        self.helper(self.A)
        self.require("fetch-skill")
        (self.a / "dirty").touch()
        args = ("--handoff", "--return-host", "peer")
        report = self.call("sample", *args)
        self.assertEqual(report["rows"]["sample"]["next"], "STOP")
        self.assertEqual(report["rows"]["fetch-skill"]["next"], "REMOTE_PULL")
        self.assertTrue(report["handoff"].startswith("STOP"))
        self.assertNotIn("git fetch", report["handoff"])
        direct = self.call("fetch-skill", *args)["handoff"]
        self.assertIn("STAGE 1", direct)
        self.assertNotIn("STAGE 2", direct)

    def test_bootstrap_respects_blocked_helper_in_bulk(self):
        helper = self.helper(self.A)
        (helper / ".gitattributes").write_text("*.txt filter=custom\n")
        commit(helper)
        self.make(self.A / "safe")
        report = self.call("--all", "--handoff", "--return-host", "peer")
        self.assertEqual(report["rows"]["safe"]["next"], "REMOTE_PULL")
        self.assertEqual(report["rows"]["fetch-skill"]["next"], "STOP")
        self.assertTrue(report["handoff"].startswith("STOP"))
        self.assertNotIn("git fetch", report["handoff"])

    def test_bootstrap_checks_helper_outside_named_graph(self):
        helper = self.helper(self.A)
        (helper / ".gitattributes").write_text("*.txt filter=custom\n")
        commit(helper)
        (self.a / "feature").touch()
        commit(self.a)
        report = self.call("sample", "--handoff", "--return-host", "peer")
        self.assertEqual(report["rows"]["sample"]["next"], "REMOTE_PULL")
        self.assertTrue(report["handoff"].startswith("STOP"))
        self.assertNotIn("git fetch", report["handoff"])

    def test_baseline_requires_an_ordinary_receiver_in_either_direction(self):
        import compare_skill as c

        helper = self.helper(self.A)
        git(self.B, "clone", "-q", "--no-local", str(helper), "fetch-skill")
        path = "tests/example.py"
        fixture = ("-----BEGIN " + "PRIVATE KEY-----").encode()
        (self.a / "tests").mkdir()
        (self.a / path).write_bytes(fixture)
        commit(self.a)
        git(self.b, "pull", "-q", "--ff-only", str(self.a), "main")
        (self.a / "improvement").touch()
        commit(self.a)
        receipt = (c.e.digest(fixture), "embedded_private_key")
        with patch.object(
            c.policy, "local_receipts", return_value={("sample", path): receipt}
        ):
            ordinary = self.named_report()
            self.assertTrue(ordinary["handoff"].startswith("STOP"))
            self.assertNotIn("--review-baseline", ordinary["handoff"])
            with self.subTest("Git-only source"):
                row = self.named_report(self.a.as_uri(), local=self.B)["rows"]["sample"]
                self.assertEqual(row["next"], "STOP")
                self.assertNotIn("baseline_review", row)

            # Even a native adaptation with installed == shared has reserved branches.
            git(self.b, "branch", "pull-skill/shared")
            git(self.b, "checkout", "-qb", "pull-skill/local")
            git(self.b, "update-ref", "refs/pull-skill/approved-local", "HEAD")
            for local, source, relation in (
                (self.A, self.B, "LOCAL_AHEAD"),
                (self.B, self.A, "REMOTE_AHEAD"),
            ):
                with self.subTest(relation):
                    report = self.named_report(source, local=local)
                    row = report["rows"]["sample"]
                    self.assertEqual(row["relation"], relation)
                    self.assertEqual(row["next"], "STOP")
                    self.assertIn("baseline", str(row["blockers"]))
                    self.assertNotIn("baseline_review", row)
                    self.assertNotIn("--review-baseline", report["handoff"])
                    self.assertNotIn("--personal-peer", report["handoff"])

    def test_receiver_gates_are_in_the_commands(self):
        from types import SimpleNamespace

        sys.path.insert(0, str(HELPER / "scripts"))
        self.addCleanup(sys.path.pop, 0)
        import handoff

        result = {
            "peer_library": str(self.B),
            "transport": "ssh",
            "helper": {"status": "BOOTSTRAP", "tip": "a" * 40, "path": "fetch-skill"},
            "rows": {
                "sample": {
                    "next": "REMOTE_PULL",
                    "baseline_review": ["tests/example.py"],
                    "local": {"tip": "b" * 40},
                    "remote": {"state": "CLEAN", "tip": "c" * 40},
                }
            },
        }
        opt = SimpleNamespace(
            return_host="other",
            return_user=None,
            return_port=None,
            return_hermes_home=None,
            all=False,
            name="sample",
        )
        message = handoff.render(result, opt, self.A.parent)
        self.assertTrue(message.startswith("STOP"))
        self.assertNotIn("--review-baseline", message)
        del result["rows"]["sample"]["baseline_review"]
        message = handoff.render(result, opt, self.A.parent)
        self.assertIn(str(self.B), message)
        self.assertIn("--host other", message)
        self.assertIn("skill_manage", message)
        self.assertNotIn("--personal-peer", message)
        plain = result["rows"]["sample"]
        plain["local"] = {"state": "PLAIN", "snapshot": "d" * 64}
        plain["remote"] = {"state": "ABSENT"}
        message = handoff.render(result, opt, self.A.parent)
        self.assertIn(
            "sample: receiver ABSENT; source file fingerprint " + "d" * 64, message
        )
        self.assertNotIn("snapshot None", message)

    def test_no_guessing(self):
        (self.a / "new").write_text("change")
        commit(self.a)
        plain = self.call("sample", "--handoff")
        self.assertNotIn("git fetch", plain["handoff"])
        self.assertIn("return", plain["handoff"].lower())
        self.helper(self.A)
        (self.b / "work").write_text("uncommitted")
        warning = self.call("sample", "--handoff", "--return-host", "example")[
            "handoff"
        ]
        self.assertNotIn("git fetch", warning)
        self.assertIn("STOP", warning)

    def test_transfer_feasibility_independent_of_history(self):
        (self.a / ".gitattributes").write_text("*.txt filter=custom\n")
        commit(self.a)
        r = self.row()
        self.assertEqual(r["relation"], "LOCAL_AHEAD")
        self.assertEqual(r["next"], "STOP")
        self.assertIn("attribute", str(r["blockers"]))

    def test_dependencies_and_contract(self):
        md = self.a / "SKILL.md"
        md.write_text(
            md.read_text().replace("version:", "depends_on: [required-skill]\nversion:")
        )
        commit(self.a)
        self.make(self.A / "required-skill")
        r = self.call("sample")
        self.assertEqual(r["rows"]["required-skill"]["relation"], "LOCAL_ONLY")
        self.assertIn("required-skill", r["rows"]["sample"]["local"]["links"])
        self.assertIn("sample", r["rows"]["required-skill"]["local_consumers"])
        for root in [self.a, self.b]:
            d = root / "references"
            d.mkdir()
            (d / "portability.md").write_text("rationale")
            (d / "portability.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "skill": "sample",
                        "portability": "generalized",
                        "contract_revision": 1,
                        "extra": root.parent.parent.name,
                    }
                )
            )
            commit(root)
        r = self.row()
        self.assertEqual(r["next"], "STOP")
        self.assertIn("contract", str(r["blockers"]))

    def contract_baseline(self):
        refs = self.a / "references"
        refs.mkdir()
        (refs / "portability.md").write_text("Choose a local binding")
        rule = {
            "schema_version": 1,
            "skill": "sample",
            "portability": "generalized",
            "contract_revision": 2,
            "migrations": [{"id": "first", "description": "original"}],
            "bindings": [
                {
                    "id": "here",
                    "source": "hermes_config",
                    "key": "fixture.unset",
                    "transfer": False,
                }
            ],
        }
        (refs / "portability.json").write_text(json.dumps(rule))
        commit(self.a)
        git(self.b, "pull", "-q", "--ff-only", str(self.a), "main")
        return rule

    def test_fast_forward_rejects_contract_removal_and_downgrade(self):
        rule = self.contract_baseline()
        path = self.a / "references/portability.json"
        path.unlink()
        commit(self.a)
        for change in ("removed", "downgraded"):
            with self.subTest(change=change):
                if change == "downgraded":
                    path.write_text(json.dumps(dict(rule, contract_revision=1)))
                    commit(self.a)
                row = self.row()
                self.assertEqual(row["relation"], "LOCAL_AHEAD")
                self.assertEqual(row["next"], "STOP")
                self.assertIn("removed or rolled back", str(row["blockers"]))

    def test_incoming_migrations_are_append_only_without_config_lookup(self):
        rule = self.contract_baseline()
        path = self.b / "references/portability.json"
        rule["contract_revision"] = 3
        rule["migrations"].append({"id": "second"})
        path.write_text(json.dumps(rule))
        commit(self.b)
        self.assertEqual(self.row()["next"], "LOCAL_PULL")
        rule["migrations"][0]["description"] = "replacement"
        path.write_text(json.dumps(rule))
        commit(self.b)
        row = self.row()
        self.assertEqual(row["relation"], "REMOTE_AHEAD")
        self.assertEqual(row["next"], "STOP")
        self.assertIn("migration rewritten", str(row["blockers"]))

    def test_file_pair_seals_discovered_git_provenance(self):
        repo = self.home / "collection"
        subdir = "skills/tools/other"
        self.make(repo / subdir, repo=False)
        git(repo, "init", "-qb", "main")
        selected = commit(repo)
        git(repo, "branch", "pull-skill/shared")
        (repo / "later").touch()
        commit(repo)
        args = ["sample", "--source-name", "other"]
        opts = {"source": repo.as_uri(), "history": False}
        report = self.call(*args, **opts)
        row = report["rows"]["sample"]
        with self.subTest(stage="comparison"):
            self.assertEqual(row["local"]["scope"], "working files")
            self.assertEqual(row["remote"]["scope"], "committed snapshot")
            self.assertEqual(row["remote"]["ref"], "refs/heads/pull-skill/shared")
            self.assertEqual(row["remote"]["subdir"], subdir)
            self.assertEqual(row["remote"]["source_revision"], selected)
            self.assertEqual(report["requested_ref"], "HEAD")
        with self.subTest(stage="history comparison"):
            diagnostic = self.call(*args, source=repo.as_uri())
            remote = diagnostic["rows"]["sample"]["remote"]
            self.assertEqual(remote["scope"], "committed snapshot")
        choices = self.home / "choices.json"
        choices.write_text(
            json.dumps(
                {
                    "comparison": report["comparison"],
                    "result": "joint",
                    "history": "fresh",
                    "behaviors": ["Keep both checks"],
                    "checks": ["Offline test"],
                    "impact": ["Review callers"],
                    "originals": "retain",
                    "ownership": "ask",
                }
            )
        )
        args.extend(["--decisions", str(choices)])
        draft = Path(self.call(*args, **opts)["draft"])
        md = draft / "SKILL.md"
        md.write_text(md.read_text().replace("name: sample", "name: joint"))
        sealed = self.call(*args, "--draft", str(draft), **opts)
        record = Path(sealed["candidate"]) / "references/consolidation.json"
        local, remote = json.loads(record.read_text())["inputs"]
        self.assertEqual(local["scope"], "working files")
        self.assertEqual(remote["tree"], row["remote"]["tree"])
        self.assertEqual(remote["scope"], "committed snapshot")
        self.assertEqual(remote["library_revision"], selected)
        self.assertEqual(remote["ref"], "refs/heads/pull-skill/shared")
        self.assertEqual(remote["subdir"], subdir)
        self.assertNotIn(str(repo), record.read_text())

    def test_git_only_managed_ref_reports_exchange_not_requested_head(self):
        shared = git(self.b, "rev-parse", "HEAD")
        git(self.b, "branch", "pull-skill/shared")
        git(self.b, "checkout", "-qb", "pull-skill/local")
        (self.b / "overlay").touch()
        commit(self.b)
        result = self.call("sample", source=self.b.as_uri())
        self.assertEqual(result["requested_ref"], "HEAD")
        remote = result["rows"]["sample"]["remote"]
        self.assertEqual(remote["source_revision"], shared)
        self.assertEqual(remote["ref"], "refs/heads/pull-skill/shared")

    def versioned_collection(self):
        repo = self.home / "collection"
        sample = self.make(repo / "skills/tools/sample", repo=False)
        dep = self.make(repo / "skills/other", repo=False)
        md = sample / "SKILL.md"
        md.write_text(
            md.read_text().replace("version:", "depends_on: [other]\nversion:")
        )
        git(repo, "init", "-qb", "main")
        selected = commit(repo)
        git(repo, "tag", "release")
        (dep / "after-release").touch()
        head = commit(repo)
        return repo, selected, head

    def test_ref_help_distinguishes_file_and_history_modes(self):
        help_text = subprocess.check_output(
            [sys.executable, "-B", str(SCRIPTS / "compare_skill.py"), "--help"],
            text=True,
            cwd=self.home,
            env=self.env,
        )
        help_text = " ".join(help_text.split())
        self.assertIn("one committed snapshot", help_text)
        self.assertIn("dependencies", help_text)
        self.assertIn("--history: NAME only", help_text)
        import pull_skill

        pull_help = " ".join(pull_skill.parser().format_help().split())
        self.assertIn("one committed snapshot", pull_help)
        self.assertIn("dependencies", pull_help)

    def test_file_ref_uses_one_committed_snapshot_for_dependencies(self):
        repo, selected, _ = self.versioned_collection()
        report = self.call(
            "sample", "--ref", "release", source=repo.as_uri(), history=False
        )
        rows = report["rows"]
        self.assertNotIn("after-release", rows["other"]["files"])
        for name, path in (
            ("sample", "skills/tools/sample"),
            ("other", "skills/other"),
        ):
            with self.subTest(name=name):
                remote = rows[name]["remote"]
                self.assertEqual(remote["scope"], "committed snapshot")
                self.assertEqual(remote["state"], "COMMITTED_ONLY")
                self.assertEqual(remote["source_revision"], selected)
                self.assertEqual(remote["ref"], "release")
                self.assertEqual(remote["subdir"], path)
                self.assertNotIn("tip", remote)
        self.assertEqual(report["requested_ref"], "release")
        self.assertEqual(report["source_revision"], selected)

    def test_git_only_ref_records_subtree_and_reads_dependencies_at_head(self):
        repo, selected, head = self.versioned_collection()
        rows = self.call("sample", "--ref", "release", source=repo.as_uri())["rows"]
        remote = rows["sample"]["remote"]
        self.assertEqual(remote["state"], "COMMITTED_ONLY")
        self.assertEqual(remote.get("scope"), "committed snapshot")
        self.assertNotIn("tip", remote)
        self.assertNotEqual(remote["snapshot"], selected)
        self.assertEqual(remote.get("source_revision"), selected)
        self.assertEqual(remote["subdir"], "skills/tools/sample")
        self.assertEqual(remote["ref"], "release")
        other = rows["other"]
        self.assertIn("after-release", other["files"])
        self.assertEqual(other["remote"]["source_revision"], head)
        self.assertEqual(other["remote"]["ref"], "HEAD")

    def test_ssh_quoted_host_and_git_only(self):
        (self.b / "change").write_text("remote")
        tip = commit(self.b)
        sh = self.home / "ssh"
        sh.write_text('#!/bin/sh\nfor last do :; done\nexec sh -c "$last"\n')
        sh.chmod(0o700)
        with tools(self.env):
            r = self.row("--host", "fixture-alias", "--hermes-home", str(self.B.parent))
            self.assertEqual(r["remote"]["tip"], tip)
            self.assertEqual(r["next"], "LOCAL_PULL")
        report = self.call(
            "sample", "--handoff", "--return-host", "peer", source=self.b.as_uri()
        )
        self.assertEqual(report["rows"]["sample"]["remote"]["state"], "COMMITTED_ONLY")
        self.assertNotIn("git fetch", report["handoff"])

    def test_review_marks_unterminated_lines_and_empty_paths(self):
        (self.b / "changed").write_bytes(b"old")
        (self.b / "removed-empty").touch()
        commit(self.b)
        git(self.a, "pull", "-q", "--ff-only", str(self.b), "main")
        (self.a / "changed").write_bytes(b"new")
        (self.a / "removed-empty").unlink()
        (self.a / "added-empty").touch()
        commit(self.a)
        row = self.row("--review")
        diff = Path(row["review_file"]).read_text()
        marker = "\\ No newline at end of file\n"
        self.assertIn(f"-old\n{marker}+new\n{marker}", diff)
        self.assertIn("--- /dev/null\n+++ here/added-empty\n", diff)
        self.assertIn("--- peer/removed-empty\n+++ /dev/null\n", diff)

    def test_review_artifact_and_secret_exclusion(self):
        (self.a / "fix").write_text("improved\n")
        commit(self.a)
        r = self.row("--review", "--details")
        path = Path(r["review_file"])
        self.assertIn("+improved", path.read_text())
        self.assertFalse(path.stat().st_mode & 0o077)
        self.assertNotIn("improved", str(r))
        (self.a / "private").write_text(
            "pass" + "word = " + repr("sample-" + "private")
        )
        commit(self.a)
        r = self.row("--review")
        self.assertEqual(r["next"], "STOP")
        self.assertNotIn("review_file", r)

    def test_file_comparison_rechecks_local_after_last_peer_read(self):
        md = self.a / "SKILL.md"
        original = md.read_text().replace("version:", "depends_on: [later]\nversion:")
        (self.b / "SKILL.md").write_text(original)
        for library in self.A, self.B:
            self.make(library / "later", repo=False)
        # Only this fake SSH exists on PATH. Edit the receiver after the
        # sender's second file read, never during catalog or notice queries.
        self.env["PATH"] = str(self.home)
        ssh = self.home / "ssh"
        for trigger, pair in (("sample", False), ("later", False), ("sample", True)):
            with self.subTest(trigger=trigger, pair=pair):
                md.write_text(original)
                (self.home / "seen").unlink(missing_ok=True)
                ssh.write_text(
                    "#!/bin/sh\nfor last do :; done\n"
                    '/bin/sh -c "$last" || exit 1\n'
                    f'case "$last" in *"/skills/{trigger}"*)\n'
                    'if [ -f "$HOME/seen" ]; then\n'
                    f'  printf "Concurrent edit.\\n" >> "$HOME/{md.relative_to(self.home)}"\n'
                    'else : > "$HOME/seen"; fi;; esac\n'
                )
                ssh.chmod(0o700)
                args = [
                    "sample",
                    "--host",
                    "fixture",
                    "--hermes-home",
                    str(self.B.parent),
                ]
                if pair:
                    args.extend(["--source-name", "sample"])
                report = self.call(*args, history=False, fail=pair)
                self.assertIn("Concurrent edit.", md.read_text())
                if pair:
                    self.assertIn("receiver changed", report["error"])
                else:
                    row = report["rows"]["sample"]
                    self.assertEqual(row["next"], "STOP")
                    self.assertEqual(row["relation"], "UNKNOWN")
                    self.assertIn("receiver changed", row["reason"])

    def test_file_comparison_stops_on_missing_supplement(self):
        source = self.make(self.B / "incoming", repo=False)
        manifest = source / "references/supplements.json"
        manifest.parent.mkdir()
        required = "scripts/venv"
        manifest.write_text(json.dumps({"schema": 1, "required": [required]}))
        row = self.call("incoming", "--review", history=False)["rows"]["incoming"]
        self.assertEqual(row["next"], "STOP")
        self.assertIn("required", row["reason"])
        self.assertNotIn("review_file", row)
        (source / "scripts").mkdir()
        (source / required).write_text("fixture")
        row = self.call("incoming", history=False)["rows"]["incoming"]
        self.assertEqual(row["next"], "LOCAL_PULL")
        self.assertIn(required, row["files"])

    def test_file_comparison_stops_on_missing_declared_skill(self):
        source = self.make(self.B / "incoming", repo=False)
        md = source / "SKILL.md"
        md.write_text(
            md.read_text().replace("version:", "depends_on: [needed]\nversion:")
        )
        rows = self.call("incoming", history=False)["rows"]
        self.assertEqual(rows["needed"]["relation"], "MISSING_BOTH")
        self.assertEqual(rows["incoming"]["next"], "STOP")
        self.assertIn("needed", rows["incoming"]["dependency_review"])

    def test_private_paths_stay_out_of_comparison_and_review(self):
        path = "withheld-example.pem"
        (self.a / "references").mkdir()
        (self.a / "references/supplements.json").write_text(
            json.dumps({"schema": 1, "required": [path]})
        )
        commit(self.a)
        for state in ("missing", "committed"):
            with self.subTest(state):
                if state == "committed":
                    (self.a / path).write_text("unrelated fixture")
                    commit(self.a)
                row = self.row("--review", "--details")
                self.assertEqual(row["next"], "STOP")
                self.assertNotIn(path, json.dumps(row))
                self.assertNotIn("review_file", row)

    def test_nonempty_profile_and_bulk_stop(self):
        self.helper(self.A)
        self.make(self.A / "safe")
        (self.a / "local").write_text("a")
        commit(self.a)
        (self.b / "local").write_text("b")
        commit(self.b)
        report = self.call("--all", "--handoff", "--return-host", "a")
        self.assertIn("safe: receiver ABSENT", report["handoff"])
        self.assertIn("sample: excluded", report["handoff"])
        self.assertEqual(report["counts"]["DIVERGED_CONFLICT"], 1)

    def test_empty_library_bootstrap(self):
        self.helper(self.A)
        shutil.rmtree(self.b)
        result = self.call("sample", "--return-host", "peer", "--handoff")
        self.assertEqual(result["rows"]["sample"]["relation"], "LOCAL_ONLY")
        self.assertIn("STAGE 1", result["handoff"])
        self.assertIn("receiver ABSENT", result["handoff"])
        self.call("sample", source=self.home / "non-existent", fail=True)

    def test_untrusted_history_message_not_rendered(self):
        (self.b / "work").write_text("non-secret")
        commit(self.b, "pass" + "word = " + repr("private-" + "fixture"))
        report = self.call("sample", "--details", "--handoff", "--return-host", "peer")
        self.assertNotIn("private-fixture", str(report))
        self.assertEqual(report["rows"]["sample"]["next"], "STOP")
