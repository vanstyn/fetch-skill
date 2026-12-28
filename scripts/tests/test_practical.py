"""Real histories, no actual agents, accounts, sites or remote applications."""

import unittest

import test_transfer as fx


class Practical(unittest.TestCase):
    def setUp(self):
        self.fx = fx.Transfer()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.local = self.fx.B / "skills/sample"

    def test_ownership_respects_ancestor_gitlinks_and_case_aliases(self):
        import engine as e
        import reconcile

        parent = self.fx.B / "skills"
        fx.git(parent, "init", "-qb", "main")
        (parent / "file").touch()
        tip = fx.commit(parent)
        dest = parent / "tools/demo"
        for path in ("tools", "Tools/Demo", "TOOLS/DEMO/asset"):
            with self.subTest(path=path):
                fx.git(
                    parent, "update-index", "--add", "--cacheinfo", "160000", tip, path
                )
                with self.assertRaises(e.Stop):
                    reconcile.independent(parent, dest)
                fx.git(parent, "update-index", "--force-remove", "--", path)
        fx.git(parent, "update-index", "--add", "--cacheinfo", "160000", tip, "tools")
        fx.git(parent, "commit", "-qm", "Parent owns category")
        fx.git(parent, "update-index", "--force-remove", "--", "tools")
        with self.assertRaises(e.Stop):
            reconcile.independent(parent, dest)

    def test_shared_library_package_with_setup_is_installable(self):
        src = self.fx.make(
            "category/sample",
            git_repo=False,
            body="Use the external project at ~/archive-app and work/runner.py.",
            meta="platforms: [macos, linux]\nrequired_commands: [missing-demo-pdf-tool]\n",
        )
        lib = self.fx.A / "skills"
        fx.git(lib, "init", "-qb", "main")
        (lib / "unrelated").write_text("never import")
        base = fx.commit(lib)
        md = src / "SKILL.md"
        md.write_text(
            md.read_text()
            + "\nCamoufox, Playwright, pypdf and pdfinfo require local setup.\n"
        )
        (src / "scripts").mkdir()
        (src / "scripts/show.py").write_text("print(42)\n")
        before = fx.git(lib, "status", "--porcelain=v1", "--untracked-files=all")
        args = ("sample",)
        plan = self.fx.plan(*args, "--review")
        row = plan["rows"]["sample"]
        self.assertEqual(row["action"], "INSTALL", row)
        self.assertTrue(row["provision"]["needed"])
        self.assertEqual(row["runtime"], "SETUP_PENDING")
        self.assertTrue(row["review_required"])
        self.fx.apply(plan, *args, error=True)
        self.fx.apply(plan, *args, "--confirm", "sample")
        dest = self.fx.B / "skills/category/sample"
        self.assertEqual((dest / "SKILL.md").read_bytes(), md.read_bytes())
        self.assertTrue((dest / "scripts/show.py").is_file())
        self.assertFalse((dest / "unrelated").exists())
        self.assertEqual(
            fx.git(lib, "status", "--porcelain=v1", "--untracked-files=all"), before
        )
        self.assertEqual(fx.git(lib, "rev-parse", "HEAD"), base)
        self.assertFalse((dest / ".git").exists())

    def test_setup_is_not_a_rewrite_vote_or_a_guarantee(self):
        self.fx.make(
            meta="required_commands: [demo-pdf-reader]\n",
            body="See /Users/fixture/manual and localhost:15300 or user@example.invalid for local setup. Use Camoufox with a dedicated browser and pdfinfo.",
        )
        report = self.fx.plan("sample")
        row = report["rows"]["sample"]
        self.assertEqual(row["action"], "INSTALL")
        self.assertNotIn("DO_NOT_TRANSFER", str(row))
        self.assertTrue(row["provision"]["needed"])
        self.assertEqual(row["runtime"], "SETUP_PENDING")
        self.fx.apply(report, "sample", "--confirm", "sample")
