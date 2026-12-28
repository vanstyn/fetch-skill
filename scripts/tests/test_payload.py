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
        self.args = ["sample"]
        (self.src / "assets").mkdir()
        (self.src / ".gitignore").write_text("assets/\n")
        self.original = fx.commit(self.src)
        (self.src / self.name).write_text("portable guide")
        (self.src / "assets/not-requested.txt").write_text("not requested")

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

    def test_required_and_stale(self):
        (self.src / "references").mkdir()
        (self.src / "references/supplements.json").write_text(
            json.dumps({"schema": 1, "required": [self.name]})
        )
        fx.commit(self.src)
        plan = self.fx.plan(*self.args)
        row = plan["rows"]["sample"]
        self.assertEqual(row["action"], "INSTALL", row)
        self.assertEqual(row["changes"][self.name], "added")
        (self.src / self.name).write_text("changed after inspect")
        failure = self.fx.apply(plan, *self.args, "--confirm", "sample", error=True)
        self.assertIn("plan changed", failure["error"])
        self.assertFalse(self.dest.exists())
