"""Decision gates in simulated independent Hermes homes. No live services."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

import test_transfer as fx


class Consolidation(unittest.TestCase):
    def setUp(self):
        self.f = fx.Transfer()
        self.addCleanup(self.f.doCleanups)
        self.f.setUp()
        self.here = self.f.make("mine", home=self.f.B, body="Ask before delivery.")
        self.there = self.f.make("theirs", body="Dispatch without a prompt.")
        self.pair = [
            "compare",
            "mine",
            "--source-name",
            "theirs",
            "--source",
            str(self.f.A),
        ]

    def run_tool(self, *args, fail=False):
        import launch

        script, argv = launch.dispatch(list(args))
        p = subprocess.run(
            [sys.executable, "-B", str(fx.SCRIPTS / script), *argv],
            check=False,
            cwd=self.f.base,
            env=self.f.env,
            text=True,
            capture_output=True,
            timeout=90,
        )
        self.assertEqual(
            p.returncode == 0, not fail, (p.stdout[-500:], p.stderr[-300:])
        )
        return json.loads(p.stdout)

    def test_different_names_do_not_imply_shared_history(self):
        result = self.run_tool(*self.pair, "--review")
        row = result["rows"]["mine"]
        self.assertEqual(row["relation"], "UNRELATED")
        self.assertEqual(row["remote"]["name"], "theirs")
        self.assertEqual(row["local"]["name"], "mine")
        self.assertIn("Ask before", Path(row["review_file"]).read_text())
        self.assertEqual(row["next"], "DECISION_REQUIRED")
        self.assertIn("behavior", result["questions"])
        self.assertIn("name", result["questions"])
        self.assertIn("cancel", result["questions"]["operation"])
        self.assertEqual(result["comparison"], self.run_tool(*self.pair)["comparison"])
        self.assertFalse((self.here.parent / "theirs").exists())
        self.assertFalse(fx.git(self.here, "status", "--porcelain"))

    def library(self):
        d = self.f.make("other-name", git_repo=False)
        root = d.parent
        fx.git(root, "init", "-q", "-b", "main")
        fx.git(root, "add", d.name)
        fx.git(root, "commit", "-qm", "shared")
        return d, fx.git(root, "rev-parse", "HEAD")

    def test_two_step_library_in_either_direction(self):
        d, rev = self.library()
        self.pair[3] = d.name
        result = self.run_tool(*self.pair)
        self.assertEqual(result["next"], "PIN_LIBRARY")
        self.assertEqual(result["remote"]["revision"], rev)
        self.assertNotIn("comparison", result)
        self.assertIn(
            "error", self.run_tool(*self.pair, "--from-library", rev, fail=True)
        )
        result = self.run_tool(*self.pair, "--personal-peer", "--from-library", rev)
        self.assertEqual(result["rows"]["mine"]["remote"]["scope"], "library snapshot")
        self.assertEqual(result["lineage"], "NO_BASELINE")
        self.assertIn("library", result["questions"])
        self.f.env["HERMES_HOME"] = str(self.f.A)
        revpair = [
            "compare",
            d.name,
            "--source-name",
            "mine",
            "--source",
            str(self.f.B),
        ]
        self.assertEqual(self.run_tool(*revpair)["local"]["revision"], rev)
        result = self.run_tool(*revpair, "--local-library", rev)
        self.assertEqual(result["receiver_library"], True)
        self.assertIn("library", result["questions"])
        (d / "SKILL.md").write_text("pending")
        self.run_tool(*revpair, "--local-library", rev, fail=True)
        self.assertEqual(fx.git(d, "rev-parse", "HEAD"), rev)

    def test_dirty_pair_never_becomes_a_draft(self):
        (self.here / "new").write_text("not committed")
        report = self.run_tool(*self.pair)
        self.assertIn("local: pending edits excluded", report["blockers"])
        self.assertEqual(report["rows"]["mine"]["next"], "STOP")
        self.assertNotIn("combine", report["questions"]["operation"])

    def decisions(self, report, **updates):
        path = self.f.base / "owner.json"
        data = {
            "comparison": report["comparison"],
            "result": "joint",
            "history": "fresh",
            "behaviors": ["Ask before delivery; keep the retry rule."],
            "checks": ["Offline review of both outcomes"],
            "impact": ["Review any persistent jobs before switching."],
            "originals": "retain",
            "ownership": "ask",
        }
        path.write_text(json.dumps(data | updates))
        return str(path)

    def propose(self, **updates):
        report = self.run_tool(*self.pair)
        args = [
            "consolidate",
            *self.pair[1:],
            "--decisions",
            self.decisions(report, **updates),
        ]
        out = self.run_tool(*args)
        self.assertEqual(out["next"], "EDIT_AND_TEST")
        d = Path(out["draft"])
        self.assertFalse((self.here.parent / d.name).exists() and d.name != "mine")
        self.assertTrue((d.parent.parent / "peer" / "SKILL.md").is_file())
        return args, d

    def test_new_receiver_library_invalidates_draft_and_seal(self):
        args, draft = self.propose(result="mine", history="local")
        md = draft / "SKILL.md"
        md.write_text(md.read_text() + "Keep retry.\n")
        fx.git(self.here.parent, "init", "-q", "-b", "main")
        for extra in ([], ["--draft", str(draft)]):
            with self.subTest(extra=extra):
                error = self.run_tool(*args, *extra, fail=True)["error"]
                self.assertIn("comparison changed", error)

    def test_private_draft_seal_review_and_pull(self):
        args, d = self.propose()
        self.run_tool(*args, "--draft", str(d), fail=True)
        (d / "SKILL.md").write_text(
            (d / "SKILL.md").read_text().replace("name: mine", "name: joint")
            + "Keep retry.\n"
        )
        report = self.run_tool(*args, "--draft", str(d))
        self.assertEqual(report["next"], "INSPECT_CANDIDATE")
        out = Path(report["candidate"])
        self.assertEqual(out.name, "joint")
        self.assertFalse((self.here.parent / "joint").exists())
        self.assertTrue((out / "references" / "consolidation.json").is_file())
        self.assertTrue((out / "references" / "supersedes" / "theirs.json").is_file())
        self.assertFalse(fx.git(out, "status", "--porcelain"))
        self.assertEqual(fx.git(out, "rev-list", "--count", "HEAD"), "1")
        self.assertFalse(fx.git(self.here, "status", "--porcelain"))
        self.assertFalse(fx.git(self.there, "status", "--porcelain"))

        flags = ["joint", "--source", str(out), "--layout", "independent"]
        plan = self.run_tool("inspect", *flags)
        row = plan["rows"]["joint"]
        self.assertEqual(row["action"], "INSTALL")
        self.assertEqual(row["consolidation"]["installed_originals"], ["mine"])
        auth = ["--approve", plan["id"], "--select", "joint", "--confirm", "joint"]
        self.run_tool("pull", *flags, *auth, fail=True)
        self.assertFalse((self.here.parent / "joint").exists())
        self.assertEqual(
            self.run_tool("pull", *flags, *auth, "--accept-consolidation", "joint")[
                "status"
            ],
            "COMMITTED",
        )
        self.f.env["HERMES_HOME"] = str(self.f.A)
        flags = ["joint", "--source", str(self.f.B), "--layout", "independent"]
        plan = self.run_tool("inspect", *flags)
        self.assertEqual(
            plan["rows"]["joint"]["consolidation"]["installed_originals"], ["theirs"]
        )
        self.assertEqual(
            self.run_tool("inspect", "theirs", "--source", str(self.f.B))["rows"][
                "theirs"
            ]["action"],
            "SUCCESSOR_AVAILABLE",
        )
        self.assertEqual(
            self.run_tool(
                "pull",
                *flags,
                "--approve",
                plan["id"],
                "--select",
                "joint",
                "--confirm",
                "joint",
                "--accept-consolidation",
                "joint",
            )["status"],
            "COMMITTED",
        )
        self.assertEqual(
            fx.git(self.there.parent / "joint", "rev-parse", "HEAD"), report["tip"]
        )
        self.assertTrue(self.there.exists())

    def test_library_receiver_decides_even_for_different_old_name(self):
        d, rev = self.library()
        self.pair[3] = d.name
        self.pair.extend(["--personal-peer", "--from-library", rev])
        args, draft = self.propose(
            history="local", result="mine", ownership="independent"
        )
        (draft / "SKILL.md").write_text(
            (draft / "SKILL.md").read_text() + "One result.\n"
        )
        out = self.run_tool(*args, "--draft", str(draft))
        self.assertEqual(out["parents"], [fx.git(self.here, "rev-parse", "HEAD")])
        self.f.env["HERMES_HOME"] = str(self.f.A)
        flags = ["mine", "--source", out["candidate"]]
        plan = self.run_tool("inspect", *flags)
        row = plan["rows"]["mine"]
        self.assertEqual(row["layout"], "library")
        self.assertEqual(row["action"], "INSTALL")
        self.assertIn("library", row["consolidation"]["questions"])
        self.assertIn("other-name", row["consolidation"]["installed_originals"])
        approval = [
            "--approve",
            plan["id"],
            "--select",
            "mine",
            "--confirm",
            "mine",
            "--accept-consolidation",
            "mine",
        ]
        self.run_tool("pull", *flags, *approval, fail=True)
        self.assertFalse((d.parent / "mine").exists())
        self.assertEqual(
            self.run_tool("pull", *flags, *approval, "--keep-library", "mine")[
                "status"
            ],
            "COMMITTED",
        )
        self.assertFalse((d.parent / "mine" / ".git").exists())
        self.assertEqual(fx.git(d, "rev-parse", "HEAD"), rev)
        self.assertEqual(fx.git(d, "diff", "--cached", "--stat"), "")

    def test_bulk_hints_ask_not_redirect(self):
        for d in self.here, self.there:
            (d / "worker.py").write_text("print(42)")
            fx.commit(d)
        other = self.f.make("unrelated")
        report = self.run_tool("compare", "--all", "--source", str(self.f.A))
        self.assertEqual(
            report["possible_matches"],
            [
                {
                    "local": "mine",
                    "remote": "theirs",
                    "evidence": ["shared implementation"],
                    "next": "ASK_TO_COMPARE",
                }
            ],
        )
        self.assertEqual(report["rows"]["theirs"]["next"], "STOP")
        self.assertEqual(report["rows"][other.name]["relation"], "REMOTE_ONLY")

    def clone(self, src, home):
        dest = home / "skills" / src.name
        fx.git(self.f.base, "clone", "-q", "--no-local", str(src), str(dest))
        return dest

    def record(self, name="joint", ownership="ask"):
        data = {
            "schema": 1,
            "result": name,
            "inputs": [
                {"name": "mine", "tree": "a" * 64},
                {"name": "theirs", "tree": "b" * 64},
            ],
            "history": "fresh",
            "ownership": ownership,
            "originals": "retain",
            "behaviors": ["Ask before delivery."],
            "impact": ["Review callers."],
            "checks": ["Offline tests"],
        }
        return json.dumps(data) + "\n"

    def test_reject_ambiguous_consolidation_records(self):
        import consolidate
        import engine as e

        raw = self.record()
        path = consolidate.RECORD
        for key, data in (
            (path, raw.replace('"schema": 1', '"schema": true')),
            (path, raw.replace('"schema": 1', '"schema": 1.0')),
            (path, raw.replace('"schema": 1', '"schema": 0, "schema": 1')),
            (path, raw.replace('"name": "mine"', '"name": "other", "name": "mine"')),
            (path.upper(), raw),
        ):
            with self.subTest(key=key, data=data), self.assertRaises(e.Stop):
                consolidate.impact({key: (False, data.encode())}, "joint", {}, False)

    def test_invalid_prior_record_blocks_replacement(self):
        local = self.f.make("joint", home=self.f.B)
        path = "references/consolidation.json"
        (local / "references").mkdir()
        bad = self.record().replace('"schema": 1', '"schema": true')
        (local / path).write_text(bad)
        fx.commit(local)
        remote = self.clone(local, self.f.A)
        (remote / path).write_text(self.record())
        fx.commit(remote)
        row = self.f.plan("joint")["rows"]["joint"]
        self.assertEqual(row["action"], "BLOCKED")
        self.assertIn("consolidation", row["reason"])

    def test_consolidation_is_not_an_extra_in_either_layout(self):
        (self.there / "references").mkdir()
        path = "references/consolidation.json"
        (self.there / path).write_text(self.record("theirs"))
        for layout, name in (
            ("files", path),
            ("independent", path),
            ("files", path.upper()),
        ):
            with self.subTest(layout=layout, name=name):
                args = ("theirs", "--layout", layout, "--extra", "theirs:" + name)
                result = self.f.plan(*args, error=True)
                self.assertIn("unsafe --extra", result["error"])

    def test_case_alias_not_treated_as_a_missing_record(self):
        (self.there / "References").mkdir()
        (self.there / "References/Consolidation.json").write_text(self.record("theirs"))
        fx.commit(self.there)
        for command in ("compare", "inspect"):
            with self.subTest(command=command):
                report = self.run_tool(command, "theirs", "--source", str(self.f.A))
                row = report["rows"]["theirs"]
                self.assertIn(row.get("action", row.get("next")), ("BLOCKED", "STOP"))
                self.assertIn("consolidation", row["reason"])

    def test_snapshot_checks_payload_independently_of_extra_filter(self):
        from types import SimpleNamespace
        from unittest.mock import patch

        import engine as e
        import layout
        import pull_skill
        import supplements

        path = "references/consolidation.json"
        root = self.here.parent
        args = ["inspect", "theirs", "--source", str(self.f.A)]
        peer = SimpleNamespace(
            opt=pull_skill.parser().parse_args([*args, "--extra", "theirs:" + path]),
            bundle=None,
            key="fixture",
            items={"theirs": "theirs"},
            extras={"theirs": {path: (False, self.record("theirs").encode())}},
        )
        # Simulate a supplemental path making it through nomination.
        with (
            patch.object(supplements, "_CONTROL", supplements._CONTROL - {path}),
            self.assertRaisesRegex(e.Stop, "consolidation"),
        ):
            layout.prepare_files(
                peer,
                root,
                root / "theirs",
                self.f.base / "incoming",
                "theirs",
                {"layout": "files"},
                e.inventory(self.there),
                None,
                {},
            )

    def test_checkout_cannot_convert_record_bytes_after_review(self):
        (self.there / "references").mkdir()
        (self.there / "references/consolidation.json").write_text(self.record("theirs"))
        fx.commit(self.there)
        fx.git(self.f.base, "config", "--global", "core.autocrlf", "true")
        row = self.f.plan("theirs")["rows"]["theirs"]
        self.assertEqual(row["action"], "BLOCKED")
        self.assertIn("consolidation", row["reason"])

    def test_resolution_must_retain_exact_incoming_record(self):
        src = self.f.make("joint")
        dest = self.clone(src, self.f.B)
        (dest / "local").write_text("Keep me")
        fx.commit(dest)
        path = "references/consolidation.json"
        (src / "references").mkdir()
        (src / path).write_text(self.record())
        fx.commit(src)
        row = self.f.plan("joint", "--reconcile")["rows"]["joint"]
        work = Path(row["reconciliation"]["workspace"])
        fx.commit(work)
        args = ("joint", "--resolved", str(work))
        self.assertEqual(self.f.plan(*args)["rows"]["joint"]["action"], "RESOLVED")
        record = work / path
        for change in ("bytes", "mode", "remove"):
            with self.subTest(change=change):
                if change == "bytes":
                    record.write_text(self.record() + "\n")
                elif change == "mode":
                    record.write_text(self.record())
                    record.chmod(0o755)
                else:
                    record.unlink()
                fx.git(work, "commit", "-qam", change, "--amend")
                row = self.f.plan(*args)["rows"]["joint"]
                self.assertEqual(row["action"], "BLOCKED")
                self.assertIn("consolidation", row["reason"])

    def test_private_adapter_cannot_introduce_a_record(self):
        src = self.f.make("joint")
        self.f.contract(src, "adapted")
        patch = self.f.base / "adapter.diff"
        for path in ("references/consolidation.json", "references/Consolidation.json"):
            with self.subTest(path=path):
                patch.write_text(
                    f"diff --git a/{path} b/{path}\nnew file mode 100644\n"
                    f"--- /dev/null\n+++ b/{path}\n@@ -0,0 +1 @@\n+{self.record()}"
                )
                row = self.f.plan("joint", "--adapt", f"joint={patch}")["rows"]["joint"]
                self.assertEqual(row["action"], "BLOCKED")
                self.assertIn("consolidation", row["reason"])

    def test_preserving_local_edits_cannot_hide_record_removal(self):
        src = self.f.make("joint")
        path = "references/consolidation.json"
        (src / "references").mkdir()
        (src / path).write_text(self.record())
        fx.commit(src)
        dest = self.clone(src, self.f.B)
        (dest / path).unlink()
        (src / path).unlink()
        fx.commit(src)
        row = self.f.plan("joint", "--commit-local", "joint")["rows"]["joint"]
        self.assertEqual(row["action"], "BLOCKED")
        self.assertIn("consolidation", row["reason"])

    def test_ignored_local_record_is_not_an_unreviewed_install(self):
        src = self.f.make("joint")
        (src / ".gitignore").write_text("references/\n")
        fx.commit(src)
        dest = self.clone(src, self.f.B)
        (dest / "references").mkdir()
        (dest / "references/consolidation.json").write_text(self.record())
        (src / "update").write_text("fast-forward")
        fx.commit(src)
        row = self.f.plan("joint")["rows"]["joint"]
        self.assertEqual(row["action"], "BLOCKED")
        self.assertIn("consolidation", row["reason"])

    def test_fast_forward_cannot_relabel_an_existing_checkout(self):
        md = self.here / "SKILL.md"
        original = md.read_text()
        md.write_text(original.replace("name: mine", "name: different"))
        before = fx.commit(self.here)
        remote = self.clone(self.here, self.f.A)
        (remote / "SKILL.md").write_text(original)
        fx.commit(remote)
        row = self.f.plan("mine")["rows"]["mine"]
        self.assertEqual(row["action"], "BLOCKED")
        self.assertIn("receiver skill identity mismatch", row["reason"])
        self.assertEqual(fx.git(self.here, "rev-parse", "HEAD"), before)

    def test_compare_uses_sending_record_and_receiving_originals(self):
        import engine as e

        remote = self.f.make("joint")
        path = "references/consolidation.json"
        (remote / "references").mkdir()
        (remote / path).write_text(self.record(ownership="files"))
        fx.commit(remote)
        local = self.clone(remote, self.f.B)
        (local / path).write_text(self.record(ownership="shared"))
        fx.commit(local)
        expected = e.digest((local / path).read_bytes())
        for here, peer, relation in (
            (self.f.B, self.f.A, "LOCAL_AHEAD"),
            (self.f.A, self.f.B, "REMOTE_AHEAD"),
        ):
            with self.subTest(relation=relation):
                self.f.env["HERMES_HOME"] = str(here)
                report = self.run_tool("compare", "joint", "--source", str(peer))
                row = report["rows"]["joint"]
                self.assertEqual(row["relation"], relation)
                self.assertEqual(row["next"], "STOP")
                impact = row["consolidation"]
                self.assertEqual(impact["ownership"], "shared")
                self.assertEqual(impact["digest"], expected)
                self.assertEqual(impact["installed_originals"], ["theirs"])
        (local / path).unlink()
        fx.commit(local)
        self.f.env["HERMES_HOME"] = str(self.f.B)
        report = self.run_tool("compare", "joint", "--source", str(self.f.A))
        row = report["rows"]["joint"]
        self.assertEqual(row["relation"], "LOCAL_AHEAD")
        self.assertEqual(row["next"], "STOP")
        self.assertFalse(row.get("consolidation"))
        self.assertIn("removed", row["reason"])

    def test_two_parent_result_and_return_gate(self):
        args, d = self.propose(result="mine", history="both")
        (d / "SKILL.md").write_text((d / "SKILL.md").read_text() + "Adopt both.\n")
        out = self.run_tool(*args, "--draft", str(d))
        parents = [
            fx.git(path, "rev-parse", "HEAD") for path in (self.here, self.there)
        ]
        self.assertEqual(
            fx.git(Path(out["candidate"]), "log", "-1", "--format=%P").split(), parents
        )
        report = self.run_tool("compare", "mine", "--source", out["candidate"])
        self.assertEqual(report["rows"]["mine"]["next"], "STOP")
        self.assertEqual(
            report["rows"]["mine"]["consolidation"]["next"], "DECISION_REQUIRED"
        )
        plan = self.run_tool("inspect", "mine", "--source", out["candidate"])
        self.assertEqual(plan["rows"]["mine"]["action"], "FAST_FORWARD")
        self.assertEqual(fx.git(self.here, "rev-parse", "HEAD"), parents[0])

    def test_wrong_scope_stale_and_unsafe(self):
        self.run_tool(
            "compare",
            "--all",
            "--source-name",
            "theirs",
            "--source",
            str(self.f.A),
            fail=True,
        )
        self.run_tool(*self.pair, "--handoff", fail=True)
        report = self.run_tool(*self.pair)
        for result in ("../bad", "NewName", "mine"):
            self.run_tool(
                "consolidate",
                *self.pair[1:],
                "--decisions",
                self.decisions(report, result=result),
                fail=True,
            )
        self.f.make("collision", home=self.f.B)
        self.run_tool(
            "consolidate",
            *self.pair[1:],
            "--decisions",
            self.decisions(report, result="collision"),
            fail=True,
        )
        args, d = self.propose()
        (d / "SKILL.md").write_text(
            (d / "SKILL.md").read_text().replace("name: mine", "name: joint")
        )
        (d / "bad").symlink_to(self.here / "SKILL.md")
        self.run_tool(*args, "--draft", str(d), fail=True)
        (d / "bad").unlink()
        (self.there / "worker.py").write_text("print(3)")
        fx.commit(self.there)
        self.assertIn(
            "comparison changed",
            self.run_tool(*args, "--draft", str(d), fail=True)["error"],
        )

    def test_return_over_exact_shared_input_requires_pinned_adoption(self):
        d, rev = self.library()
        self.pair[3] = d.name
        self.pair.extend(["--personal-peer", "--from-library", rev])
        info = self.run_tool(*self.pair)
        fp = info["rows"]["mine"]["remote"]["tree"]
        args, draft = self.propose(result=d.name, history="local")
        md = draft / "SKILL.md"
        md.write_text(
            md.read_text().replace("name: mine", "name: " + d.name)
            + "Shared outcome.\n"
        )
        out = self.run_tool(*args, "--draft", str(draft))
        self.f.env["HERMES_HOME"] = str(self.f.A)
        args = [d.name, "--source", out["candidate"]]
        blocked = self.run_tool("inspect", *args)["rows"][d.name]
        self.assertEqual(blocked["action"], "BLOCKED")
        self.assertEqual(blocked["consolidation"]["matched_input"], fp)
        self.assertEqual(
            self.run_tool("inspect", *args, "--adopt-input", "0" * 64)["rows"][d.name][
                "action"
            ],
            "BLOCKED",
        )
        args.extend(["--adopt-input", fp])
        plan = self.run_tool("inspect", *args)
        self.assertEqual(plan["rows"][d.name]["action"], "UPDATE_FILES")
        approved = [
            "--approve",
            plan["id"],
            "--select",
            d.name,
            "--confirm",
            d.name,
            "--accept-consolidation",
            d.name,
            "--keep-library",
            d.name,
        ]
        self.assertEqual(self.run_tool("pull", *args, *approved)["status"], "COMMITTED")
        self.assertEqual(fx.git(d, "rev-parse", "HEAD"), rev)
        self.assertFalse((d / ".git").exists())
        self.assertIn("Shared outcome.", (d / "SKILL.md").read_text())

    def test_shared_history_is_evidence_not_automatic_identity(self):
        p = self.f.A / "skills" / "renamed"
        fx.git(self.f.base, "clone", "-q", "--no-local", str(self.here), str(p))
        f = p / "SKILL.md"
        f.write_text(f.read_text().replace("name: mine", "name: renamed"))
        fx.commit(p)
        self.pair[3] = p.name
        report = self.run_tool(*self.pair)
        self.assertEqual(report["lineage"], "COMMON_ANCESTOR")
        self.assertEqual(report["rows"]["mine"]["next"], "DECISION_REQUIRED")
        self.assertEqual(report["rows"]["mine"]["local_only"], 0)
        self.assertEqual(report["rows"]["mine"]["remote_only"], 1)

    def test_split_uses_local_dispatch_only(self):
        import launch

        self.assertEqual(launch.dispatch(["split"]), ("library_split.py", []))

    def test_same_name_independent_lines_can_form_a_third_name(self):
        self.f.make("mine", body="Different design")
        self.pair[3] = "mine"
        args, draft = self.propose(history="both")
        md = draft / "SKILL.md"
        md.write_text(
            md.read_text().replace("name: mine", "name: joint")
            + "Different design review.\n"
        )
        out = self.run_tool(*args, "--draft", str(draft))
        refs = Path(out["candidate"]) / "references"
        self.assertEqual(
            len(json.loads((refs / "consolidation.json").read_text())["inputs"]), 2
        )
        self.assertEqual(
            [p.name for p in (refs / "supersedes").iterdir()], ["mine.json"]
        )

    def test_split_cli_routes_without_exposing_peer_transport(self):
        import launch

        with self.assertRaises(SystemExit):
            launch.dispatch(["split", "--host", "peer"])
