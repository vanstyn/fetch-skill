"""Reconciliation regressions using only disposable local profiles."""

import json
import os
import runpy
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import test_transfer as fixtures


class Reconcile(unittest.TestCase):
    def setUp(self):
        self.t = fixtures.Transfer()
        self.addCleanup(self.t.doCleanups)
        self.t.setUp()

    def test_adoption_preserves_plain_receiver_contract(self):
        t = self.t
        template = t.make(home=t.C)
        t.contract(template, "generalized", 2)
        plain = t.A / "skills/sample"
        shutil.copytree(template, plain, ignore=shutil.ignore_patterns(".git"))
        t.sync("sample", "--confirm", "sample")
        peer = t.B / "skills/sample"
        for change in ("downgrade", "removal"):
            with self.subTest(change=change):
                if change == "downgrade":
                    t.contract(peer, "generalized", 1)
                else:
                    (peer / "references/portability.json").unlink()
                    fixtures.commit(peer)
                plan = t.plan("sample", "--adopt", "sample", source=t.B, target=t.A)
                row = plan["rows"]["sample"]
                self.assertEqual(row["adoption"], "verified matching snapshot")
                self.assertEqual(row["action"], "BLOCKED")
                self.assertIn("contract conflict", row["reason"])
                self.assertFalse((plain / ".git").exists())

    def test_matching_git_receiver_publishes_first_plain_baseline_once(self):
        t = self.t
        source = t.make(git_repo=False)
        live = t.make(home=t.B)
        head = fixtures.git(live, "rev-parse", "HEAD")
        refs = ("for-each-ref", "--format=%(objectname)", "refs/pull-skill/snapshots/")
        plan = t.plan("sample")
        self.assertEqual(fixtures.git(live, *refs), "")
        result = t.apply(plan, "sample")
        self.assertEqual(result["rows"]["sample"]["action"], "BASELINED")
        original = Path(result["transaction"]) / "original/sample"
        self.assertEqual(fixtures.git(original, *refs), "")
        self.assertEqual(fixtures.git(live, *refs), head)
        self.assertEqual(fixtures.git(live, "rev-parse", "HEAD"), head)
        inode = live.stat().st_ino
        repeat = t.sync("sample")["rows"]["sample"]
        self.assertEqual(repeat["action"], "IDENTICAL")
        self.assertNotIn("after", repeat)
        self.assertEqual(live.stat().st_ino, inode)
        (source / "new").write_text("update")
        update = t.sync("sample")["rows"]["sample"]
        self.assertEqual(update["action"], "FAST_FORWARD")
        self.assertEqual(fixtures.git(live, "rev-parse", "HEAD^"), head)
        self.assertEqual(fixtures.git(live, *refs), update["installed"])
        self.assertEqual((live / "new").read_text(), "update")

    def test_skips_through_retained_identical_cycle(self):
        t = self.t
        t.make(meta="depends_on: [helper]\n")
        helper = t.make("helper", meta="depends_on: [other, missing]\n")
        other = t.make(
            "other",
            meta="depends_on: [helper, missing, older]\nrelated_skills: [advisory, absent]\n",
        )
        older, advisory = t.make("older"), t.make("advisory")
        for p in (helper, other, older, advisory):
            shutil.copytree(p, t.B / "skills" / p.name)
        for p in (older, advisory):
            (p / "fix").write_text("update")
            fixtures.commit(p)
        plan = t.plan("sample")
        for p in (helper, other):
            self.assertEqual(plan["rows"][p.name]["action"], "IDENTICAL")
        refusal = t.apply(plan, "sample", error=True)
        self.assertIn("--accept-skips", refusal["error"])
        result = t.apply(plan, "sample", "--accept-skips")
        self.assertEqual(result["selected"], ["sample"])
        self.assertCountEqual(
            result["skipped_requirements"],
            [
                ["helper", "missing", "required"],
                ["other", "missing", "required"],
                ["other", "older", "required"],
                ["other", "advisory", "related"],
            ],
        )

    def interrupt(self, point, *names):
        t = self.t
        for name in names:
            source = t.make(name)
            shutil.copytree(source, t.B / "skills" / name)
            (source / "change").write_text(name)
            fixtures.commit(source)
        plan = t.plan("--all")
        run = subprocess.run(
            [
                sys.executable,
                "-B",
                __file__,
                "--fault",
                point,
                names[-1],
                "pull",
                "--all",
                "--source",
                str(t.A / "skills"),
                "--approve",
                plan["id"],
                "--select",
                ",".join(names),
            ],
            check=False,
            env=t.env,
            capture_output=True,
            text=True,
        )
        self.assertEqual(run.returncode, 2, (run.stdout, run.stderr))
        self.assertIn("KeyboardInterrupt", json.loads(run.stdout)["error"])
        (log,) = (t.B / "pull-skill/transactions").glob("*/journal.json")
        report = json.loads(log.read_text())
        self.assertEqual(report["failure"], "KeyboardInterrupt")
        return report

    def test_interrupt_immediately_after_original_rename(self):
        report = self.interrupt("after", "sample")
        live = self.t.B / "skills/sample"
        self.assertEqual(report["status"], "ROLLED_BACK")
        self.assertTrue((live / "SKILL.md").is_file())
        self.assertEqual(
            fixtures.git(live, "rev-parse", "HEAD"), report["rows"]["sample"]["local"]
        )

    def test_interrupt_before_original_rename(self):
        report = self.interrupt("before", "sample")
        self.assertEqual(report["status"], "ROLLED_BACK")
        live = self.t.B / "skills/sample"
        self.assertTrue((live / "SKILL.md").is_file())
        self.assertFalse((live / "change").exists())

    def test_interrupt_with_concurrent_writer_needs_recovery(self):
        report = self.interrupt("concurrent", "sample")
        self.assertEqual(report["status"], "RECOVERY_REQUIRED")
        self.assertEqual((self.t.B / "skills/sample/edit").read_text(), "keep")
        original = Path(report["transaction"]) / "original/sample"
        self.assertEqual(
            fixtures.git(original, "rev-parse", "HEAD"),
            report["rows"]["sample"]["local"],
        )
        self.t.make("other")
        refusal = self.t.apply(
            self.t.plan("other"), "other", select="other", error=True
        )
        self.assertIn("pending recovery", refusal["error"])

    def test_rollback_disjoint_paths_for_candidate_prefixed_skill(self):
        report = self.interrupt("installed", "candidate-z", "z")
        self.assertEqual(report["status"], "ROLLED_BACK")
        for name in ("candidate-z", "z"):
            live = self.t.B / "skills" / name
            displaced = Path(report["transaction"]) / "displaced" / name
            self.assertEqual(
                fixtures.git(live, "rev-parse", "HEAD"), report["rows"][name]["local"]
            )
            self.assertFalse((live / "change").exists())
            self.assertEqual((displaced / "change").read_text(), name)


# Run the CLI with fresh Hermes imports in the fixture home, not the test runner.
if __name__ == "__main__" and sys.argv[1:2] == ["--fault"]:
    point, name = sys.argv[2:4]
    del sys.argv[1:4]
    live = Path(os.getenv("HERMES_HOME")) / "skills" / name
    rename = Path.rename

    def inject(path, target):
        if (
            point == "installed"
            and target == live
            and path.parent.name.startswith("plan-")
        ):
            rename(path, target)
            raise KeyboardInterrupt
        if point != "installed" and path == live:
            if point != "before":
                rename(path, target)
                if point == "concurrent":
                    path.mkdir()
                    (path / "edit").write_text("keep")
            raise KeyboardInterrupt
        return rename(path, target)

    with patch.object(Path, "rename", inject):
        runpy.run_path(str(fixtures.SCRIPTS / "pull_skill.py"), run_name="__main__")
