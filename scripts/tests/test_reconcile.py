"""Reconciliation regressions using only disposable local profiles."""

import shutil
import unittest

import test_transfer as fixtures


class Reconcile(unittest.TestCase):
    def setUp(self):
        self.t = fixtures.Transfer()
        self.addCleanup(self.t.doCleanups)
        self.t.setUp()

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
            (p / "assets").mkdir()
            (p / "assets/fix").write_text("update")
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
