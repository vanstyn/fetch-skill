"""Real receiver dispatch, synthetic agent homes, no live SSH or profile switching."""

import json
import shlex
import subprocess
import sys
import unittest
from pathlib import Path

import test_transfer as fx

# isort: split
import launch


class Agents(unittest.TestCase):
    def setUp(self):
        self.f = fx.Transfer()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.root = self.f.B
        self.coder = self.agent(self.root, "coder")
        self.peer = self.f.make("tools/sample", self.coder, False, "From coder")

    def agent(self, root, name):
        d = root / "profiles" / name
        (d / "skills").mkdir(parents=True)
        (d / "SOUL.md").write_text("never disclose this text")
        return d

    def cli(self, *args, receiver=None, error=False):
        script, argv = launch.dispatch(list(args))
        p = subprocess.run(
            [sys.executable, "-B", str(fx.SCRIPTS / script), *argv],
            check=False,
            cwd=self.f.base,
            env=dict(self.f.env, HERMES_HOME=str(receiver or self.root)),
            capture_output=True,
            text=True,
            timeout=60,
        )
        self.assertEqual(
            p.returncode == 0, not error, (args, p.stdout[-500:], p.stderr[-500:])
        )
        self.assertNotIn("never disclose", p.stdout + p.stderr)
        self.assertNotIn("Traceback", p.stderr)
        return {} if error else json.loads(p.stdout)

    def remote(self):
        ssh = self.f.base / "ssh"
        ssh.write_text(
            '#!/bin/sh\nprintf "%s\\n" "$@" >"$HOME/args"\nfor last do :; done\n'
            '/bin/sh -c "$last" >"$HOME/wire" || exit 1\nexec /bin/cat "$HOME/wire"\n'
        )
        ssh.chmod(0o700)
        self.enterContext(fx.tools(self.f.env))
        return ["--host", "fixture", "--user", "alice", "--port", "2222"]

    def test_single_profile_and_repeat(self):
        src = ["sample", "--source-agent", "coder"]
        md = self.peer / "SKILL.md"
        stamp = md.stat().st_mtime_ns
        target = self.root / "skills/tools/sample"
        plan = self.cli("inspect", *src)
        self.assertEqual(plan["source_agent"], "coder")
        self.assertEqual(plan["rows"]["sample"]["action"], "INSTALL")
        self.assertFalse(target.exists())
        self.assertEqual(
            self.cli("pull", *src, "--expect-plan", plan["id"])["status"], "COMMITTED"
        )
        self.assertEqual((target / "SKILL.md").read_bytes(), md.read_bytes())
        self.assertFalse((target / ".git").exists())
        self.assertEqual(self.cli("pull", *src)["status"], "UNCHANGED")
        self.assertEqual(
            self.cli("compare", *src)["rows"]["sample"]["relation"], "IDENTICAL"
        )
        self.assertEqual(md.stat().st_mtime_ns, stamp)
        self.assertFalse((self.coder / "pull-skill").exists())
        md.write_text(md.read_text() + "Revised\n")
        self.assertEqual(self.cli("pull", *src)["status"], "COMMITTED")
        self.assertEqual((target / "SKILL.md").read_bytes(), md.read_bytes())

    def test_named_receiver_and_default(self):
        other = self.agent(self.root, "review-2")
        self.f.make("starter", self.root, False)
        for name, source, relative in [
            ("sample", "coder", "tools/sample"),
            ("starter", "default", "starter"),
        ]:
            self.assertEqual(
                self.cli("pull", name, "--source-agent", source, receiver=other)[
                    "status"
                ],
                "COMMITTED",
            )
            self.assertTrue((other / "skills" / relative / "SKILL.md").is_file())
        self.assertFalse((self.root / "skills/tools/sample").exists())
        self.assertEqual(
            self.cli("agents", receiver=other)["agents"],
            ["default", "coder", "review-2"],
        )

    def test_discovery_in_nested_custom_root_matches_resolution(self):
        native = self.f.base / ".hermes"
        self.agent(native, "unrelated")
        custom = native / "isolated/root"
        receiver = self.agent(custom, "reviewer")
        sender = self.agent(custom, "engineer")
        self.f.make("sample", sender, False)
        report = self.cli("agents", receiver=receiver)
        self.assertEqual(report["agents"], ["default", "engineer", "reviewer"])
        r = self.cli(
            "inspect", "sample", "--source-agent", "engineer", receiver=receiver
        )
        self.assertEqual(r["rows"]["sample"]["action"], "INSTALL")

    def test_local_discovery_exact_ids_only(self):
        self.invalid_profiles(self.root)
        self.assertEqual(
            self.cli("agents"), {"transport": "local", "agents": ["default", "coder"]}
        )
        self.assertEqual(
            self.cli("compare", "--all", "--source-agent=coder")["source_agent"],
            "coder",
        )
        for name in ("shadow", "retired", "ghost", "absent"):
            self.cli("inspect", "sample", "--source-agent", name, error=True)

    def invalid_profiles(self, root):
        self.agent(root, "retired")
        d = root / "profiles"
        (d / ".deleted").mkdir()
        (d / ".deleted/retired").touch()
        (d / "shadow").symlink_to(d / "coder")
        self.f.make("sample", d / "ghost", False)

    def test_remote_discovery_and_scoping(self):
        host = self.remote()
        for root, options in [
            (self.f.base / ".hermes", host),
            (self.f.C, [*host, "--hermes-home", str(self.f.C)]),
        ]:
            remote = self.agent(root, "coder")
            self.invalid_profiles(root)
            self.f.make("remote-only", remote, False)
            self.f.make("parent-only", root, False)
            (remote / "SKILL.md").write_text("not a source")
            self.assertEqual(
                self.cli("agents", *options),
                {"transport": "ssh", "agents": ["default", "coder"]},
            )
            self.assertNotIn(b"never disclose", (self.f.base / "wire").read_bytes())
            self.assertIn("2222\nalice@fixture\n", (self.f.base / "args").read_text())
            for name, skill in [("default", "parent-only"), ("coder", "remote-only")]:
                r = self.cli("inspect", "--all", *options, "--source-agent", name)
                self.assertEqual(list(r["rows"]), [skill])
            self.cli(
                "pull", "parent-only", *options, "--source-agent", "retired", error=True
            )
        result = self.cli("pull", "remote-only", *host, "--source-agent", "coder")
        self.assertEqual(result["status"], "COMMITTED")
        self.assertTrue((self.root / "skills/remote-only/SKILL.md").is_file())

    def test_no_fallback_or_ambiguous_selector(self):
        for args in [
            ["--source", str(self.coder)],
            ["--host", ""],
            ["--user", "nobody"],
            ["--port", "23"],
            ["--hermes-home", str(self.root)],
            ["--source-agent", "default"],
            ["--history"],
            ["--ref", "release"],
        ]:
            self.cli("compare", "sample", "--source-agent", "coder", *args, error=True)
        for bad in ("", "../coder", "Coder", " coder", "coder\n", "a" * 65):
            self.cli("pull", "sample", "--source-agent", bad, error=True)
        with self.assertRaises(SystemExit):
            launch.dispatch(["pull", "sample", "file:///path", "--source-agent=coder"])
        self.assertFalse((self.root / "skills/tools/sample").exists())

    def share_coder_skills(self, category=""):
        library = self.coder / "skills" / category
        (self.root / "config.yaml").write_text(
            json.dumps({"skills": {"external_dirs": [str(library)]}})
        )

    def test_shared_pair_has_no_consolidation_choices(self):
        self.share_coder_skills()
        report = self.cli(
            "compare", "sample", "--source-name", "sample", "--source-agent", "coder"
        )
        row = report["rows"]["sample"]
        self.assertEqual(row["relation"], "SHARED_INSTALLATION")
        self.assertEqual(row["next"], "NONE")
        self.assertNotIn("questions", report)
        self.assertNotIn("comparison", report)

    def test_plain_source_pair_rejects_consolidating_one_installation(self):
        local = self.f.make("tools/sample", self.root, False, "From coder")
        plan = self.cli("inspect", "sample", "--source", str(local))
        guarded = plan["rows"]["sample"]
        self.assertEqual(guarded["action"], "BLOCKED")
        self.assertEqual(guarded["reason"], "source/destination overlap")
        args = ["sample", "--source-name", "sample", "--source", str(self.peer)]
        separate = self.cli("compare", *args)
        self.assertEqual(separate["rows"]["sample"]["next"], "DECISION_REQUIRED")
        choices = self.choices(separate)
        local.rename(self.f.base / "original")
        self.share_coder_skills()
        with self.subTest(action="compare"):
            report = self.cli("compare", *args)
            row = report["rows"]["sample"]
            self.assertEqual(row["relation"], "SHARED_INSTALLATION")
            self.assertEqual(row["next"], "NONE")
            self.assertNotIn("questions", report)
            self.assertNotIn("comparison", report)
        with self.subTest(action="consolidate"):
            self.cli("consolidate", *args, "--decisions", choices, error=True)
            self.assertFalse(list((self.root / "cache/scratch").glob("combine-*")))

    def test_ssh_pair_matching_local_path_is_not_shared(self):
        self.share_coder_skills()
        report = self.cli(
            "compare",
            "sample",
            "--source-name",
            "sample",
            *self.remote(),
            "--hermes-home",
            str(self.coder),
        )
        self.assertEqual(report["rows"]["sample"]["next"], "DECISION_REQUIRED")
        self.assertIn("questions", report)

    def test_shared_physical_installation(self):
        self.share_coder_skills()
        src = ["sample", "--source-agent", "coder"]
        self.assertEqual(
            self.cli("compare", *src)["rows"]["sample"]["relation"],
            "SHARED_INSTALLATION",
        )
        r = self.cli("pull", *src)
        self.assertEqual(r["status"], "UNCHANGED")
        self.assertEqual(r["rows"]["sample"]["action"], "SHARED_INSTALLATION")
        self.assertFalse((self.root / "skills/tools/sample").exists())
        self.assertFalse((self.root / "skills/.curator_ledger.jsonl").exists())

    def test_shared_dependency_still_requires_missing_leaf(self):
        from pull_skill import dependency_scope

        self.f.make("starter", self.coder, False, meta="depends_on: [helper]\n")
        self.f.make("tools/helper", self.coder, False, meta="depends_on: [leaf]\n")
        self.share_coder_skills("tools")
        plan = self.cli("pull", "starter", "--source-agent", "coder")
        rows = plan["rows"]
        self.assertEqual(rows["helper"]["action"], "SHARED_INSTALLATION")
        self.assertEqual(rows["leaf"]["action"], "UNAVAILABLE")
        self.assertEqual(
            dependency_scope(rows, ["starter"]),
            ({"starter", "helper"}, [("helper", "leaf", "required")]),
        )
        self.assertEqual(plan["status"], "DECISION_REQUIRED")
        self.assertFalse((self.root / "skills/starter").exists())

    def test_approval_pins_agent_and_library(self):
        alt = self.agent(self.root, "other")
        self.f.make("tools/sample", alt, False, "From coder")
        pin = self.cli("inspect", "sample", "--source-agent", "coder")["id"]
        self.cli(
            "pull",
            "sample",
            "--source-agent",
            "other",
            "--expect-plan",
            pin,
            error=True,
        )
        (self.coder / "skills").rename(self.coder / "old")
        self.f.make("tools/sample", self.coder, False, "From coder")
        self.cli(
            "pull",
            "sample",
            "--source-agent",
            "coder",
            "--expect-plan",
            pin,
            error=True,
        )
        self.assertFalse((self.root / "skills/tools/sample").exists())

    def test_active_named_creation_root_still_needs_review(self):
        receiver = self.agent(self.root, "review")
        (receiver / "config.yaml").write_text(
            json.dumps({"skills": {"create_dir": "custom"}})
        )
        r = self.cli("pull", "sample", "--source-agent", "coder", receiver=receiver)
        self.assertEqual(r["status"], "DECISION_REQUIRED")
        self.assertEqual(r["rows"]["sample"]["action"], "INSTALL")
        self.assertEqual(
            Path(r["rows"]["sample"]["path"]), receiver / "custom/tools/sample"
        )
        self.assertFalse((receiver / "custom/tools/sample").exists())

    def test_never_write_inside_source(self):
        external = self.coder / "extra"
        external.mkdir()
        (self.root / "config.yaml").write_text(
            json.dumps({"skills": {"create_dir": str(external)}})
        )
        report = self.cli("pull", "sample", "--source-agent", "coder")
        self.assertEqual(report["status"], "BLOCKED")
        self.assertFalse(list(external.iterdir()))

    def test_validate_base_before_connecting(self):
        host = self.remote()
        for base in ["/", "~", "~/.", "/invalid/./home", "/tmp/../other", "relative"]:
            with self.subTest(root=base):
                (self.f.base / "args").unlink(missing_ok=True)
                self.cli(
                    "inspect",
                    "sample",
                    *host,
                    "--hermes-home",
                    base,
                    "--source-agent",
                    "coder",
                    error=True,
                )
                self.assertFalse((self.f.base / "args").exists())

    def test_self_is_read_only(self):
        r = self.cli("pull", "sample", "--source-agent", "coder", receiver=self.coder)
        self.assertEqual(r["status"], "UNCHANGED")
        self.assertEqual(r["rows"]["sample"]["action"], "SHARED_INSTALLATION")

    def test_tombstone_after_catalog_blocks_ssh_bytes(self):
        import agent_source
        import engine
        import file_peer
        import pull_skill

        host = self.remote()
        opt = pull_skill.parser().parse_args(
            [
                "pull",
                "sample",
                *host,
                "--hermes-home",
                str(self.root),
                "--source-agent",
                "coder",
            ]
        )
        agent_source.resolve(opt)
        peer = file_peer.Peer(opt, self.f.base, self.root / "skills")
        self.assertIn("sample", peer.items)
        deleted = self.root / "profiles/.deleted"
        deleted.mkdir()
        (deleted / "coder").touch()
        with self.assertRaises(engine.Stop):
            peer.files("sample")
        self.assertEqual((self.f.base / "wire").read_bytes(), b"")

    def test_local_return_prompt_names_both_ends(self):
        review = self.agent(self.root, "review")
        for home, expected in ((self.root, "default"), (review, "review")):
            self.f.make("starter", home, False)
            out = self.cli(
                "compare",
                "starter",
                "--source-agent",
                "coder",
                "--handoff",
                receiver=home,
            )
            msg = out["handoff"]
            self.assertIn("receiving agent coder", msg)
            self.assertIn(f"compare starter --source-agent {expected}", msg)
            self.assertNotIn("--host", msg)
            self.assertFalse((self.coder / "skills/starter").exists())

    def test_ssh_return_prompt_names_receiver_and_checks_return_home(self):
        remote = self.agent(self.f.base / ".hermes", "coder")
        self.f.make("tools/sample", self.root, False)
        args = [
            "compare",
            "sample",
            *self.remote(),
            "--source-agent",
            "coder",
            "--handoff",
            "--return-host",
            "laptop",
        ]
        with self.subTest(home="active"):
            msg = self.cli(*args)["handoff"]
            self.assertIn("receiving agent coder", msg)
            flags = ["--host", "laptop", "--hermes-home", str(self.root)]
            self.assertIn(f"compare sample {shlex.join(flags)}", msg)
            reverse = self.cli("compare", "sample", *flags, receiver=remote)
            self.assertEqual(reverse["rows"]["sample"]["relation"], "REMOTE_ONLY")
        with self.subTest(home="wrong"):
            msg = self.cli(*args, "--return-hermes-home", str(self.f.C))["handoff"]
            self.assertTrue(msg.startswith("STOP"), msg)

    def test_named_ssh_return_rejects_external_or_custom_installation(self):
        base = self.f.base / ".hermes"
        self.agent(base, "coder")
        (base / "skills").mkdir()
        args = [
            "compare",
            "sample",
            *self.remote(),
            "--handoff",
            "--return-host",
            "laptop",
        ]
        self.share_coder_skills()
        ordinary = self.cli(*args)["handoff"]
        self.assertIn(
            "On the receiving agent, use fetch-skill to compare sample --host laptop",
            ordinary,
        )
        for location in ("external", "custom"):
            with self.subTest(location=location):
                if location == "custom":
                    (self.root / "config.yaml").write_text(
                        "skills:\n  create_dir: custom\n"
                    )
                    (self.root / "custom").mkdir()
                    self.peer.rename(self.root / "custom/sample")
                report = self.cli(*args, "--source-agent", "coder")
                self.assertEqual(report["rows"]["sample"]["relation"], "LOCAL_ONLY")
                self.assertTrue(report["handoff"].startswith("STOP"), report["handoff"])

    def test_named_ssh_return_requires_unique_catalog_match(self):
        self.agent(self.f.base / ".hermes", "coder")
        host = self.remote()
        for case in ("visible", "excluded", "wrong-copy", "ambiguous", "unreadable"):
            with self.subTest(case=case):
                base = self.f.C / case
                # Hermes filters literal venv; file_peer also excludes case variants.
                category = "Venv" if case in ("excluded", "wrong-copy") else "tools"
                selected = self.f.make(f"{category}/sample", base, False)
                # Only the selected skill is an external root for the active receiver.
                (self.root / "config.yaml").write_text(
                    json.dumps({"skills": {"external_dirs": [str(selected)]}})
                )
                if case in ("wrong-copy", "ambiguous"):
                    self.f.make("other/sample", base, False)
                if case == "unreadable":
                    (base / "skills/broken").symlink_to(base / "missing")
                report = self.cli(
                    "compare",
                    "sample",
                    *host,
                    "--source-agent",
                    "coder",
                    "--handoff",
                    "--return-host",
                    "laptop",
                    "--return-hermes-home",
                    str(base),
                )
                self.assertEqual(report["rows"]["sample"]["relation"], "LOCAL_ONLY")
                msg = report["handoff"]
                if case == "visible":
                    flags = ["--host", "laptop", "--hermes-home", str(base)]
                    self.assertIn(f"compare sample {shlex.join(flags)}", msg)
                else:
                    self.assertTrue(msg.startswith("STOP"), msg)

    def test_named_return_checks_only_the_containing_home(self):
        from unittest.mock import patch

        import compare_skill
        import file_compare
        import file_peer
        from agent.skill_utils import TIER_EXTERNAL
        from tools import skills_tool

        selected = self.f.make("venv/sample", self.f.C, False)
        args = [
            "compare",
            "sample",
            *self.remote(),
            "--hermes-home",
            str(self.root),
            "--source-agent",
            "coder",
            "--handoff",
            "--return-host",
            "laptop",
        ]
        # Model a receiver exposing the literal venv/sample directory despite
        # native listing filters. Keep real lookup, file reads and return catalog.
        roots = ([(TIER_EXTERNAL, selected)], self.root / "skills")
        with patch.object(sys, "argv", args):
            opt = compare_skill.options()
        peer = file_peer.Peer(opt, self.f.base, self.root / "skills")
        with (
            patch.object(file_peer, "Peer", return_value=peer),
            patch.object(skills_tool, "skill_search_dirs", return_value=roots),
            patch.object(
                skills_tool, "find_all_skills", return_value=[{"name": "sample"}]
            ),
            patch.object(file_peer, "_catalog", wraps=file_peer._catalog) as catalog,
        ):
            for base in (self.f.A, self.f.C):
                with self.subTest(base=base):
                    opt.return_hermes_home = str(base)
                    report = file_compare.report(opt, self.f.base, self.root)
                    self.assertEqual(report["rows"]["sample"]["relation"], "DIFFERENT")
                    msg = report["handoff"]
                    self.assertTrue(msg.startswith("STOP"), msg)
                    if base == self.f.A:
                        catalog.assert_not_called()

    def test_named_local_return_rejects_excluded_category(self):
        selected = self.f.make("Venv/sample", self.root, False)
        (self.root / "config.yaml").write_text(
            json.dumps({"skills": {"external_dirs": [str(selected)]}})
        )
        report = self.cli("compare", "sample", "--source-agent", "coder", "--handoff")
        self.assertEqual(report["rows"]["sample"]["relation"], "DIFFERENT")
        self.assertTrue(report["handoff"].startswith("STOP"), report["handoff"])

    def test_linked_library_and_root_descriptors(self):
        (self.coder / "SKILL.md").write_text("never disclose this text")
        (self.coder / "skills/SKILL.md").write_text("never disclose this text")
        report = self.cli("inspect", "--all", "--source-agent", "coder")
        self.assertEqual(list(report["rows"]), ["sample"])
        (self.coder / "skills").rename(self.coder / "backup")
        (self.coder / "skills").symlink_to(self.coder / "backup")
        self.cli("pull", "sample", "--source-agent", "coder", error=True)
        self.assertFalse((self.root / "skills/tools/sample").exists())

    def test_stale_receipt_has_no_deletion_authority(self):
        assets = self.peer / "assets"
        assets.mkdir()
        (assets / "example.txt").write_text("original")
        src = ["sample", "--source-agent", "coder"]
        self.assertEqual(self.cli("pull", *src)["status"], "COMMITTED")
        self.coder.rename(self.root / "profiles/old")
        self.agent(self.root, "coder")
        self.f.make("tools/sample", self.coder, False, "From coder")
        self.assertEqual(self.cli("pull", *src)["status"], "UNCHANGED")
        self.assertEqual(
            (self.root / "skills/tools/sample/assets/example.txt").read_text(),
            "original",
        )

    def choices(self, report):
        choices = self.f.base / "choices.json"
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
        return str(choices)

    def test_consolidate_rejects_pair_that_becomes_shared(self):
        # Two distinct copies can have identical bytes. Keep the old decisions
        # valid for those bytes but change discovery to expose only one copy.
        local = self.f.make("tools/sample", self.root, False, "From coder")
        args = ["sample", "--source-name", "sample", "--source-agent", "coder"]
        report = self.cli("compare", *args)
        self.assertEqual(report["rows"]["sample"]["next"], "DECISION_REQUIRED")
        choices = self.choices(report)
        local.rename(self.f.base / "original")
        self.share_coder_skills()
        self.cli("consolidate", *args, "--decisions", choices, error=True)
        self.assertFalse(list((self.root / "cache/scratch").glob("combine-*")))

    def test_cross_name_draft(self):
        self.f.make("local", self.root, False)
        args = ["local", "--source-name", "sample", "--source-agent", "coder"]
        report = self.cli("compare", *args)
        self.assertEqual(report["source_agent"], "coder")
        draft = self.cli("consolidate", *args, "--decisions", self.choices(report))
        self.assertTrue((Path(draft["draft"]) / "SKILL.md").exists())
        self.assertFalse((self.root / "skills/joint").exists())
