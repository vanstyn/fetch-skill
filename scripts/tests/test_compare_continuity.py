"""Read-only reverse decisions and per-receiver compatibility."""

import json
import unittest

import test_compare as fx


class Decisions(unittest.TestCase):
    def test_enclosing_report_is_committed_metadata_only(self):
        import shutil

        shutil.rmtree(self.fx.b / ".git")
        fx.git(self.fx.B, "init", "-q", "-b", "main")
        tip = fx.commit(self.fx.B)
        (self.fx.b / "SKILL.md").write_text("uncommitted content")
        report = self.fx.call(
            "sample", "--diagnose-enclosing", "--handoff", "--return-host", "peer"
        )
        row = report["rows"]["sample"]
        self.assertEqual(row["relation"], "UNKNOWN")
        self.assertEqual(row["next"], "STOP")
        self.assertEqual(row["enclosing"]["revision"], tip)
        self.assertEqual(row["enclosing"]["status"]["unstaged"], 1)
        self.assertNotIn("uncommitted content", json.dumps(report))
        self.assertNotIn("git fetch", report["handoff"])

    def setUp(self):
        self.fx = fx.Compare()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.fx.helper(self.fx.A)

    def test_windows_simulation_never_recommends_the_posix_helper(self):
        (self.fx.a / "feature").touch()
        fx.commit(self.fx.a)
        r = self.fx.call(
            "sample", "--peer-os", "windows", "--handoff", "--return-host", "peer"
        )
        self.assertEqual(r["rows"]["sample"]["relation"], "LOCAL_AHEAD")
        self.assertTrue(r["handoff"].startswith("STOP"))
        self.assertNotIn("git fetch", r["handoff"])

    def test_empty_trial_links_do_not_revive_a_removed_dependency(self):
        md = self.fx.a / "SKILL.md"
        original = md.read_text()
        self.fx.require("obsolete")
        fx.git(self.fx.b, "pull", "-q", "--ff-only", "origin", "main")
        md.write_text(original)
        fx.commit(self.fx.a)
        (self.fx.b / "feature").touch()
        fx.commit(self.fx.b)

        rows = self.fx.call("sample")["rows"]
        self.assertEqual(rows["obsolete"]["relation"], "MISSING_BOTH")
        row = rows["sample"]
        self.assertEqual(row["relation"], "DIVERGED_CLEAN")
        self.assertEqual(row["trial_links"], {})
        self.assertEqual(row["next"], "RECONCILE_LOCALLY_FIRST")
        self.assertNotIn("dependency_review", row)

    def test_transitive_platform_mismatch_stops_an_otherwise_eligible_handoff(self):
        self.fx.require("middle")
        self.fx.make(self.fx.A / "middle", body="Lo" + "ad `helper` before use.")
        d = self.fx.make(self.fx.A / "helper")
        md = d / "SKILL.md"
        md.write_text(
            md.read_text().replace("version:", "platforms: [macos]\nversion:")
        )
        fx.commit(d)
        r = self.fx.call(
            "sample", "--peer-os", "linux", "--handoff", "--return-host", "peer"
        )
        self.assertEqual(r["rows"]["helper"]["next"], "STOP")
        self.assertIn("helper", r["rows"]["sample"]["dependency_review"])
        self.assertEqual(r["rows"]["sample"]["next"], "STOP")
        self.assertNotIn("git fetch", r["handoff"])

    def test_major_rewrite_is_a_choice_even_when_fast_forwardable(self):
        first = fx.git(self.fx.a, "rev-parse", "HEAD")
        (self.fx.a / "references").mkdir()
        (
            self.fx.a / "references/transfer-notes.md"
        ).write_text(f"""## preview | rewrite | sample | {first}
Original: No clear final action.
Owner input: Owner requested preview instead of delivery.
Decision: Split the workflow.
Differences: Delivery removed.
Return: Keep existing behavior or adopt separately.
macOS: partial - local fixtures.
Linux: untested - no runner.
Windows: unsupported - no UI adapter.
""")
        fx.commit(self.fx.a)
        report = self.fx.call(
            "sample", "--review", "--handoff", "--return-host", "peer"
        )
        row = report["rows"]["sample"]
        self.assertEqual(row["relation"], "LOCAL_AHEAD")
        self.assertEqual(row["next"], "STOP")
        self.assertEqual(row["new_decisions"], ["preview"])
        self.assertNotIn("Owner requested", json.dumps(report))
        self.assertNotIn("git fetch", report["handoff"])
        self.assertIn("Owner requested", fx.Path(row["review_file"]).read_text())

    def test_identical_dependency_needing_only_platform_notes_is_reviewed(self):
        self.fx.require("kit")
        kit = self.fx.make(self.fx.A / "kit")
        md = kit / "SKILL.md"
        md.write_text(
            md.read_text().replace("version:", "platforms: [linux]\nversion:")
        )
        fx.commit(kit)
        fx.git(self.fx.B, "clone", "-q", "--no-local", str(kit), "kit")

        rows = self.fx.call("sample", "--peer-os", "linux")["rows"]
        self.assertEqual(rows["kit"]["relation"], "IDENTICAL")
        env = rows["kit"]["remote"]["transfer"]
        self.assertTrue(env["notes_needed"])
        self.assertFalse(env["signals"] or env["setup_fields"] or env["decisions"])
        self.assertEqual(rows["sample"]["next"], "REMOTE_PULL")
        self.assertEqual(rows["sample"].get("dependency_review"), ["kit"])

    def test_identical_dependency_may_be_recorded_unsupported_on_new_os(self):
        self.fx.require("kit")
        kit = self.fx.make(self.fx.A / "kit")
        rev = fx.git(kit, "rev-parse", "HEAD")
        (kit / "references").mkdir()
        (
            kit / "references/transfer-notes.md"
        ).write_text(f"""## launch | platform | kit | {rev}
Original: Desktop handoff.
Owner input: Not requested.
Decision: Check the interactive step first.
Differences: Documentation only.
Return: Test before use.
macOS: partial - browser launch.
Linux: unsupported - missing desktop adapter.
Windows: untested - no runner.
""")
        fx.commit(kit)
        fx.git(self.fx.B, "clone", "-q", "--no-local", str(kit), "kit")
        result = self.fx.call(
            "sample", "--peer-os", "linux", "--handoff", "--return-host", "peer"
        )
        self.assertEqual(result["rows"]["kit"]["relation"], "IDENTICAL")
        self.assertEqual(result["rows"]["sample"]["next"], "STOP")
        self.assertNotIn("git fetch", result["handoff"])

    def test_successor_has_a_review_pointer_not_a_bootstrap(self):
        new = self.fx.make(self.fx.B / "replacement")
        (new / "references").mkdir()
        (new / "references/origin.json").write_text(
            json.dumps(
                {"schema": 1, "prototype": "sample", "replacement": "replacement"}
            )
        )
        fx.commit(new)
        report = self.fx.call("sample", "--handoff", "--return-host", "peer")
        row = report["rows"]["sample"]
        self.assertEqual(row["relation"], "SUCCESSOR_AVAILABLE")
        self.assertEqual(row.get("review_reference"), "references/transfer-notes.md")
        self.assertNotIn("git fetch", report["handoff"])
