"""Recommendations tested on disposable pairs only."""

import json
import unittest

import test_compare as fx


class Practical(unittest.TestCase):
    def setUp(self):
        self.fx = fx.Compare()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()

    def test_history_only_fast_forward_is_still_a_return_route(self):
        fx.git(self.fx.a, "commit", "-qm", "Tested integration", "--allow-empty")
        row = self.fx.row()
        self.assertTrue(row["content_equal"])
        self.assertEqual(row["relation"], "LOCAL_AHEAD")
        self.assertEqual(row["next"], "REMOTE_PULL")
        self.assertEqual(row["remote_only"], 0)

    def conflict(self):
        for repo, word in ((self.fx.a, "local"), (self.fx.b, "remote")):
            (repo / "new").write_text(word)
            fx.commit(repo)

    def test_conflict_defers_migration_for_new_local_contract(self):
        refs = self.fx.a / "references"
        refs.mkdir()
        (refs / "portability.md").write_text("Local rationale")
        rule = {
            "schema_version": 1,
            "skill": "sample",
            "portability": "generalized",
            "contract_revision": 1,
        }
        (refs / "portability.json").write_text(json.dumps(rule))
        self.conflict()
        row = self.fx.row()
        self.assertEqual(row["conflicts"], ["new"])
        self.assertEqual(row["next"], "RESOLVE_LOCALLY_FIRST", row["blockers"])
        self.assertIn("review both deltas", row["local_work"])

    def test_conflict_defers_migration_but_not_same_revision_disagreement(self):
        rule = self.fx.contract_baseline()
        path = "references/portability.json"
        rule["contract_revision"] = 3
        rule["migrations"].append({"id": "second"})
        (self.fx.a / path).write_text(json.dumps(rule))
        self.conflict()
        row = self.fx.row()
        self.assertEqual(row["conflicts"], ["new"])
        self.assertEqual(row["next"], "RESOLVE_LOCALLY_FIRST", row["blockers"])
        self.assertIn("portability migrations require local review", row["review"])

        rule["migrations"][-1]["id"] = "different"
        (self.fx.b / path).write_text(json.dumps(rule))
        fx.commit(self.fx.b)
        row = self.fx.row()
        self.assertEqual(row["next"], "STOP")
        self.assertIn("contract conflict: same revision differs", row["blockers"])
        self.assertNotIn("--reconcile", row["local_work"])

    def test_conflict_platform_gate_checks_both_tips_even_with_pending_work(self):
        md = self.fx.b / "SKILL.md"
        md.write_text(
            md.read_text().replace("version:", "platforms: [windows]\nversion:")
        )
        self.conflict()
        for side, dirty in (("remote", False), ("local", False), ("remote", True)):
            with self.subTest(side=side, dirty=dirty):
                if dirty:
                    (self.fx.b / "pending").touch()
                result = (
                    self.fx.named_report(self.fx.A, local=self.fx.B)
                    if side == "local"
                    else self.fx.named_report()
                )
                row = result["rows"]["sample"]
                self.assertEqual(row["conflicts"], ["new"])
                self.assertEqual(row["next"], "STOP")
                self.assertIn(
                    side + ": declared platform excludes", str(row["blockers"])
                )
                self.assertIn(result["local_os"], str(row["blockers"]))
                self.assertNotIn("--reconcile", row["local_work"])
                self.assertIn("platform", row["local_work"])
                self.assertTrue(result["handoff"].startswith("STOP"))
                if dirty:
                    self.assertIn("uncommitted", row["reason"])
                    self.assertNotIn("--committed-source", row["local_work"])

    def test_clean_merge_platform_gate_checks_inputs_not_just_the_merged_tree(self):
        md = self.fx.a / "SKILL.md"
        original = md.read_text()
        md.write_text(original.replace("version:", "platforms: [windows]\nversion:"))
        fx.commit(self.fx.a)
        fx.git(self.fx.b, "pull", "-q", "--ff-only", str(self.fx.a), "main")
        (self.fx.b / "SKILL.md").write_text(original)
        fx.commit(self.fx.b)
        (self.fx.a / "feature").touch()
        fx.commit(self.fx.a)
        row = self.fx.row()
        self.assertEqual(row["relation"], "DIVERGED_CLEAN")
        self.assertEqual(row["next"], "STOP")
        self.assertIn("local: declared platform excludes", str(row["blockers"]))
        self.assertNotIn("--reconcile", row["local_work"])

    def test_conflict_routes_to_local_agent_and_never_a_reverse_merge(self):
        self.fx.require("missing-helper")
        md = self.fx.b / "SKILL.md"
        md.write_text(md.read_text() + "\nUse pdfinfo.\n")
        self.conflict()
        r = self.fx.call("sample", "--handoff", "--return-host", "receiver")
        row = r["rows"]["sample"]
        self.assertTrue(row["remote"]["provision"]["needed"])
        self.assertEqual(r["rows"]["missing-helper"]["relation"], "MISSING_BOTH")
        self.assertEqual(row["next"], "RESOLVE_LOCALLY_FIRST")
        self.assertIn("review both deltas", row["local_work"])
        self.assertNotIn("git fetch", r["handoff"])
        (self.fx.b / "pending").write_text("private")
        r = self.fx.call("sample", "--handoff", "--return-host", "receiver")
        row = r["rows"]["sample"]
        self.assertEqual(row["next"], "STOP")
        self.assertIn("review both deltas", row["local_work"])
        self.assertIn("committed snapshot", row["local_work"])
        self.assertIn(fx.git(self.fx.b, "rev-parse", "HEAD"), row["local_work"])
        self.assertNotIn("git fetch", r["handoff"])

    def test_existing_receipt_on_divergent_tips_routes_to_review_not_rejection(self):
        from unittest.mock import patch

        import compare_skill as c

        file = "marker.py"
        raw = ("-----BEGIN " + "PRIVATE KEY-----").encode()
        (self.fx.a / file).write_bytes(raw)
        fx.commit(self.fx.a)
        fx.git(self.fx.b, "pull", "-q", "--ff-only", str(self.fx.a), "main")
        for repo, letter in ((self.fx.a, "left"), (self.fx.b, "right")):
            (repo / letter).touch()
            fx.commit(repo)
        with patch.object(
            c.policy,
            "local_receipts",
            return_value={("sample", file): (c.e.digest(raw), "embedded_private_key")},
        ):
            row = self.fx.named_report()["rows"]["sample"]
            self.assertEqual(
                row["next"], "RECONCILE_LOCALLY_FIRST", row.get("blockers")
            )
            self.assertIn("separate safety review", row["local_work"])
            (self.fx.b / "pending.txt").touch()
            row = self.fx.named_report()["rows"]["sample"]
            self.assertEqual(row["next"], "STOP")
            self.assertIn("committed snapshot", row["local_work"])
            self.assertIn("separate safety review", row["local_work"])

    def test_remote_committed_advancement_is_still_investigable_when_dirty(self):
        (self.fx.b / "improvement").touch()
        tip = fx.commit(self.fx.b)
        (self.fx.b / "pending").touch()
        row = self.fx.row()
        self.assertEqual(row["next"], "STOP")
        self.assertIn("committed snapshot " + tip, row.get("local_work", ""))
        self.assertNotIn("--reconcile", row["local_work"])

    def test_handoff_orders_setup_and_offline_tests_not_implicit_rewrite(self):
        self.fx.helper(self.fx.A)
        md = self.fx.a / "SKILL.md"
        md.write_text(md.read_text() + "\nUse a dedicated Camoufox GUI and pdfinfo.\n")
        fx.commit(self.fx.a)
        result = self.fx.call(
            "sample", "--peer-os", "macos", "--return-host", "a", "--handoff"
        )
        self.assertEqual(result["rows"]["sample"]["next"], "REMOTE_PULL")
        self.assertTrue(result["rows"]["sample"]["local"]["provision"]["needed"])
        msg = result["handoff"]
        self.assertIn("install", msg)
        self.assertNotIn("--independent-receiver", msg)
        self.assertIn("skill_manage", msg)
        self.assertIn("offline", msg)
        self.assertIn("untested", msg)

    def test_bulk_handoff_replaces_all_for_git_owned_receiver_root(self):
        self.fx.helper(self.fx.A)
        self.fx.make(self.fx.A / "safe")
        msg = self.fx.call("--all", "--return-host", "a", "--handoff")["handoff"]
        self.assertIn("inspect --all ", msg)
        self.assertIn("selection", msg)
        self.assertNotIn("--independent-receiver", msg)

    def test_missing_required_skill_needs_provisioning_not_a_blanket_refusal(self):
        self.fx.helper(self.fx.A)
        self.fx.require("missing-helper")
        r = self.fx.call("sample", "--return-host", "a", "--handoff")
        row = r["rows"]["sample"]
        self.assertEqual(row["next"], "REMOTE_PULL")
        self.assertIn("missing-helper", row["dependency_review"])
        self.assertIn("missing-helper", r["handoff"])
        self.assertNotIn("--accept-skips", r["handoff"])
