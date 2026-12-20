"""Supplemental publication. Receiver commits only user-named implementation files."""

import json
import unittest

import test_transfer as fx


class Extras(unittest.TestCase):
    def setUp(self):
        self.fx = fx.Transfer()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.src = self.fx.make()
        self.dest = self.fx.B / "skills/sample"
        self.name = "assets/guide.txt"
        self.args = ["sample", "--extra", "sample:" + self.name]
        (self.src / "assets").mkdir()
        (self.src / ".gitignore").write_text("assets/\n")
        self.original = fx.commit(self.src)
        (self.src / self.name).write_text("portable guide")
        (self.src / "assets/not-requested.txt").write_text("not requested")

    def test_received_but_not_in_source_history(self):
        r = self.fx.plan("sample")["rows"]["sample"]
        self.assertIn(self.name, r["outside_git"]["ignored"])
        self.assertNotIn("supplements", r)
        report = self.fx.plan(*self.args)
        row = report["rows"]["sample"]
        self.assertIn(self.name, row["supplements"])
        self.fx.apply(report, *self.args, error=True)
        self.fx.apply(report, *self.args, "--confirm", "sample")
        self.assertEqual((self.dest / self.name).read_text(), "portable guide")
        self.assertFalse((self.dest / "assets/not-requested.txt").exists())
        self.assertEqual(fx.git(self.src, "rev-parse", "HEAD"), self.original)
        self.assertEqual(fx.git(self.dest, "rev-parse", "HEAD^"), self.original)
        self.assertTrue(fx.git(self.dest, "ls-files", self.name))
        self.assertFalse(fx.git(self.dest, "status", "--porcelain"))
        previous = fx.git(self.dest, "rev-parse", "HEAD")
        self.fx.sync(*self.args, "--confirm", "sample")
        self.assertEqual(fx.git(self.dest, "rev-parse", "HEAD"), previous)
        (self.src / self.name).write_text("new version")
        self.assertIn("collision", self.fx.plan(*self.args)["rows"]["sample"]["reason"])

    def test_sensitive_extra_name_not_repeated_in_plan(self):
        (self.src / self.name).write_text("-----BEGIN " + "PRIVATE KEY-----")
        plan = self.fx.plan(*self.args)
        self.assertIn("sensitive file", plan["rows"]["sample"]["reason"])
        self.assertNotIn(self.name, json.dumps(plan))

    def test_withheld_requirement_not_in_plan(self):
        path = "assets/withheld.pem"
        (self.src / "references").mkdir()
        (self.src / "references/supplements.json").write_text(
            json.dumps({"schema": 1, "required": [path]})
        )
        fx.commit(self.src)
        plan = self.fx.plan("sample")
        self.assertEqual(plan["rows"]["sample"]["action"], "BLOCKED")
        self.assertNotIn(path, json.dumps(plan))

    def test_control_files_not_supplementable(self):
        import engine as e
        import supplements

        for path in (
            "references/supplements.json",
            "references/portability.json",
            "references/portability.md",
            "references/origin.json",
            "references/supersedes/prototype.json",
        ):
            for name in (path, path.swapcase()):
                with self.subTest(name=name), self.assertRaises(e.Stop):
                    supplements.parse(["sample:" + name])

    def test_extra_cannot_inject_unmet_requirement(self):
        path = "references/supplements.json"
        (self.src / "references").mkdir()
        (self.src / path).write_text(
            json.dumps({"schema": 1, "required": ["missing.txt"]})
        )
        result = self.fx.plan("sample", "--extra", "sample:" + path, error=True)
        self.assertIn("unsafe --extra", result["error"])

    def test_adapter_cannot_drop_required_file(self):
        (self.src / "references").mkdir()
        (self.src / "references/supplements.json").write_text(
            json.dumps({"schema": 1, "required": ["guide.txt"]})
        )
        (self.src / "guide.txt").write_text("guide\n")
        self.fx.contract(self.src, "adapted")
        patch = self.fx.base / "adapter.diff"
        patch.write_text(
            "diff --git a/guide.txt b/guide.txt\ndeleted file mode 100644\n"
            "--- a/guide.txt\n+++ /dev/null\n@@ -1 +0,0 @@\n-guide\n"
        )
        args = ("sample", "--adapt", "sample=" + str(patch), "--confirm", "sample")
        plan = self.fx.plan(*args)
        row = plan["rows"]["sample"]
        self.assertEqual(row["action"], "BLOCKED")
        self.assertIn("required", row["reason"])
        self.fx.apply(plan, *args, error=True)
        self.assertFalse(self.dest.exists())

    def test_withheld_inventory_changes_invalidate_approval(self):
        before = self.fx.plan(*self.args)
        hidden = self.src / "assets/withheld.pem"
        hidden.write_text("not requested")
        after = self.fx.plan(*self.args)
        self.assertNotIn(hidden.name, json.dumps(after))
        self.assertNotEqual(before["id"], after["id"])
        self.fx.apply(before, *self.args, "--confirm", "sample", error=True)
        self.assertFalse(self.dest.exists())

    def test_required_and_stale(self):
        (self.src / "references").mkdir()
        (self.src / "references/supplements.json").write_text(
            json.dumps({"schema": 1, "required": [self.name]})
        )
        fx.commit(self.src)
        self.assertIn("required", self.fx.plan("sample")["rows"]["sample"]["reason"])
        r = self.fx.plan(*self.args)
        (self.src / self.name).write_text("changed after inspect")
        self.fx.apply(r, *self.args, "--confirm", "sample", error=True)
        self.assertFalse(self.dest.exists())
