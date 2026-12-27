"""Real histories, no actual agents, accounts, sites or remote applications."""

import subprocess
import sys
import unittest
from pathlib import Path

import test_transfer as fx


class Practical(unittest.TestCase):
    def setUp(self):
        self.fx = fx.Transfer()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.local = self.fx.B / "skills/sample"

    def diverge(self):
        self.peer = self.fx.make()
        (self.peer / "calc.py").write_text("def calculate(x): return x\n")
        self.base = fx.commit(self.peer)
        self.fx.sync("sample")
        (self.local / "calc.py").write_text("def calculate(x): return x * 2\n")
        (self.local / "own").write_text("local")
        self.here = fx.commit(self.local, "Scale inputs")
        (self.peer / "calc.py").write_text("def calculate(x): return max(0, x)\n")
        (self.peer / "theirs").write_text("peer")
        self.there = fx.commit(self.peer, "Clamp negative results")

    def workspace(self, *opts):
        plan = self.fx.plan("sample", "--reconcile", *opts)
        row = plan["rows"]["sample"]
        self.assertEqual(row["action"], "RESOLVE_IN_PRIVATE", row)
        self.assertEqual(row["reconciliation"]["base"], self.base)
        self.assertEqual(row["reconciliation"]["conflicts"], ["calc.py"])
        return Path(row["reconciliation"]["workspace"])

    def finish(self, work):
        (work / "calc.py").write_text("def calculate(x): return max(0, x * 2)\n")
        fx.git(work, "add", "--", "calc.py")
        subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                "import runpy; f=runpy.run_path('calc.py')['calculate'];assert f(-1)==0 and f(3)==6",
            ],
            cwd=work,
            env={"HOME": str(self.fx.base), "TMPDIR": str(self.fx.base)},
            check=True,
        )
        fx.git(work, "commit", "-qm", "Retain input scaling and negative clamp")
        return fx.git(work, "rev-parse", "HEAD")

    def test_analyze_resolve_and_return_as_fast_forward(self):
        self.diverge()
        initial = self.fx.plan("sample")["rows"]["sample"]
        self.assertEqual(initial["action"], "BLOCKED")
        self.assertIn("--reconcile", initial["recommendation"])
        work = self.workspace()
        self.assertFalse(work.is_relative_to(self.fx.B / "skills"))
        self.assertEqual(fx.git(work, "rev-parse", "MERGE_HEAD"), self.there)
        self.assertEqual(fx.git(work, "rev-parse", "receiver"), self.here)
        self.assertEqual(fx.git(work, "rev-parse", "incoming"), self.there)
        args = ("sample", "--resolved", str(work))
        self.assertEqual(self.fx.plan(*args)["rows"]["sample"]["action"], "BLOCKED")
        resolved = self.finish(work)
        self.assertEqual(fx.git(self.local, "rev-parse", "HEAD"), self.here)
        self.assertEqual(fx.git(self.peer, "rev-parse", "HEAD"), self.there)
        plan = self.fx.plan(*args)
        row = plan["rows"]["sample"]
        self.assertEqual(row["action"], "RESOLVED", row)
        self.assertEqual(row["resolution"], resolved)
        self.assertTrue(row["return_ancestor"])
        self.fx.apply(plan, *args, error=True)
        self.fx.apply(plan, *args, "--confirm", "sample")
        self.assertEqual(fx.git(self.local, "rev-parse", "HEAD"), resolved)
        self.assertEqual(
            fx.git(self.local, "show", "-s", "--format=%P"),
            self.here + " " + self.there,
        )
        opts = {"source": self.fx.B, "target": self.fx.A}
        back = self.fx.plan("sample", **opts)
        self.assertEqual(back["rows"]["sample"]["action"], "FAST_FORWARD")
        self.fx.apply(back, "sample", **opts)
        self.assertEqual(fx.git(self.peer, "rev-parse", "HEAD"), resolved)
        self.assertEqual(fx.git(self.peer, "status", "--porcelain"), "")
        self.assertTrue(
            (self.peer / "own").exists() and (self.peer / "theirs").exists()
        )

    def test_dirty_source_commit_only_includes_neither_pending_file_nor_edit(self):
        self.diverge()
        (self.peer / "calc.py").write_text("never send this")
        (self.peer / "private.txt").write_text("omit me")
        self.assertEqual(self.fx.plan("sample")["rows"]["sample"]["action"], "BLOCKED")
        flags = ("--personal-peer", "--committed-source", self.there)
        work = self.workspace(*flags)
        self.assertNotIn("never send this", (work / "calc.py").read_text())
        self.assertFalse((work / "private.txt").exists())
        self.finish(work)
        args = ("sample", *flags, "--resolved", str(work))
        plan = self.fx.plan(*args)
        self.assertTrue(plan["rows"]["sample"]["pending_excluded"])
        self.fx.apply(plan, *args, "--confirm", "sample")
        self.assertEqual((self.peer / "calc.py").read_text(), "never send this")
        self.assertFalse((self.local / "private.txt").exists())
        self.assertEqual(fx.git(self.peer, "rev-parse", "HEAD"), self.there)
        self.assertEqual(
            self.fx.plan("sample", "--personal-peer", "--committed-source", self.base)[
                "rows"
            ]["sample"]["action"],
            "BLOCKED",
        )

    def test_private_branch_or_implicit_pin_cannot_use_committed_source(self):
        self.diverge()
        flags = ("--personal-peer", "--committed-source", self.there)
        self.fx.plan("sample", "--committed-source", self.there, error=True)
        self.fx.plan(
            "sample", "--personal-peer", "--committed-source", "HEAD", error=True
        )
        self.fx.plan("sample", *flags, "--ref", "main", error=True)
        fx.git(self.peer, "branch", "pull-skill/shared")
        fx.git(self.peer, "checkout", "-qb", "pull-skill/local")
        (self.peer / "private").touch()
        self.assertEqual(
            self.fx.plan("sample", *flags)["rows"]["sample"]["action"], "BLOCKED"
        )

    def test_workspace_requires_receiver_identity_and_platform_review(self):
        import continuity

        self.diverge()
        md = self.peer / "SKILL.md"
        excluded = "macos" if continuity.HOST != "macos" else "linux"
        md.write_text(
            md.read_text().replace(
                "name: sample", f"name: sample\nplatforms: [{excluded}]"
            )
        )
        fx.commit(self.peer)
        row = self.fx.plan("sample", "--reconcile")["rows"]["sample"]
        self.assertEqual(row["action"], "BLOCKED")
        self.assertIn("platform", row["reason"])
        self.assertFalse(list((self.fx.B / "pull-skill").glob("resolve-*")))

    def test_refuse_markers_and_moved_parents(self):
        self.diverge()
        work = self.workspace()
        fx.git(work, "add", "calc.py")
        fx.git(work, "commit", "-qm", "Mistaken marker commit")
        args = ("sample", "--resolved", str(work))
        self.assertIn("markers", self.fx.plan(*args)["rows"]["sample"]["reason"])
        (work / "calc.py").write_text("def calculate(x): return max(0, x * 2)\n")
        fx.git(work, "add", "calc.py")
        fx.git(work, "commit", "-q", "--amend", "--no-edit")
        plan = self.fx.plan(*args)
        self.assertEqual(plan["rows"]["sample"]["action"], "RESOLVED")
        (self.peer / "later").touch()
        fx.commit(self.peer)
        self.fx.apply(plan, *args, "--confirm", "sample", error=True)
        self.assertEqual(self.fx.plan(*args)["rows"]["sample"]["action"], "BLOCKED")
        self.assertEqual(fx.git(self.local, "rev-parse", "HEAD"), self.here)

    def test_ordinary_independent_receiver_in_untracked_library_path(self):
        self.peer = self.fx.make()
        self.fx.sync("sample")
        parent = self.local.parent
        fx.git(parent, "init", "-qb", "main")
        (parent / "other").touch()
        fx.git(parent, "add", "--", "other")
        fx.git(parent, "commit", "-qm", "unrelated root")
        (self.peer / "new").touch()
        tip = fx.commit(self.peer)
        args = ("sample", "--independent-receiver")
        plan = self.fx.plan(*args)
        self.assertEqual(plan["rows"]["sample"]["action"], "FAST_FORWARD")
        self.fx.apply(plan, *args, "--confirm", "sample")
        self.assertEqual(fx.git(self.local, "rev-parse", "HEAD"), tip)
        self.assertEqual(fx.git(parent, "ls-files"), "other")
        fx.git(parent, "update-index", "--add", "--cacheinfo", "160000", tip, "sample")
        self.fx.plan(*args, error=True)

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

    def test_unsupported_modes_rejected_before_fetching_git_url(self):
        import engine as e
        import pull_skill
        import reconcile

        for args in (
            ["--personal-peer", "--committed-source", "a" * 40],
            ["--personal-peer", "--from-library", "a" * 40],
            ["--reconcile"],
            ["--resolved", str(self.fx.base)],
        ):
            with self.subTest(flag=args[-1]):
                opts = pull_skill.parser().parse_args(
                    ["inspect", "sample", "--source", "file:///absent.git", *args]
                )
                with self.assertRaisesRegex(e.Stop, "directory"):
                    reconcile.validate(opts)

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
        args = (
            "sample",
            "--personal-peer",
            "--from-library",
            base,
            "--working-file",
            "SKILL.md",
            "--working-file",
            "scripts/show.py",
        )
        plan = self.fx.plan(*args, "--review")
        row = plan["rows"]["sample"]
        self.assertEqual(row["action"], "IMPORTED", row)
        self.assertEqual(row["enclosing"]["revision"], base)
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
        self.assertEqual(fx.git(dest, "status", "--porcelain"), "")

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

    def test_origin_evidence_does_not_expand_platform_declaration(self):
        import continuity
        import engine as e

        src = self.fx.make(
            meta="platforms: [macos]\n", body="Uses macOS browser automation."
        )
        if continuity.HOST != "macos":
            root = self.fx.base / "macos-draft"
            e.init(root)
            e.integrate(root, e.fetch(root, str(src), "HEAD"))
            continuity.document(
                root, "sample", e.tree_files(root, "HEAD"), known="macos"
            )
            self.assertIn("Windows: unsupported", (root / continuity.NOTES).read_text())
            self.assertEqual(
                self.fx.plan("sample")["rows"]["sample"]["action"], "BLOCKED"
            )
            return
        args = (
            "sample",
            "--document-platform",
            "sample",
            "--known-working-on",
            "macos",
        )
        self.assertEqual(
            self.fx.plan(
                "sample", "--document-platform", "sample", "--known-working-on", "linux"
            )["rows"]["sample"]["action"],
            "BLOCKED",
        )
        plan = self.fx.plan(*args, "--review")
        root = Path(plan["review"]) / "sample"
        note = (root / "references/transfer-notes.md").read_text()
        self.assertIn("owner-reported", note)
        self.assertIn("macOS: partial", note)
        self.assertIn("Linux: unsupported", note)
        self.assertIn("Windows: unsupported", note)
        self.assertEqual(
            (root / "SKILL.md").read_bytes(), (src / "SKILL.md").read_bytes()
        )

    def test_manual_result_cannot_erase_incoming_contract(self):
        self.diverge()
        self.fx.contract(self.peer, "generalized")
        self.there = fx.git(self.peer, "rev-parse", "HEAD")
        work = self.workspace()
        fx.git(
            work,
            "rm",
            "-q",
            "-f",
            "--",
            "references/portability.json",
            "references/portability.md",
        )
        self.finish(work)
        row = self.fx.plan("sample", "--resolved", str(work))["rows"]["sample"]
        self.assertEqual(row["action"], "BLOCKED")
        self.assertIn("contract", row["reason"])

    def test_fresh_helper_install_inside_parent_with_a_tracked_sibling(self):
        self.fx.make("tools/demo")
        parent = self.fx.B / "skills"
        fx.git(parent, "init", "-qb", "main")
        self.fx.make("tools/existing", home=self.fx.B, git_repo=False)
        parent_tip = fx.commit(parent)
        args = ("demo", "--independent-receiver", "--confirm", "demo")
        result = self.fx.sync(*args, select="demo")
        self.assertTrue(result["rows"]["demo"]["discovered"])
        self.assertEqual(fx.git(parent, "rev-parse", "HEAD"), parent_tip)
        self.assertEqual(fx.git(parent, "ls-files"), "tools/existing/SKILL.md")
        self.assertEqual(fx.git(parent / "tools/demo", "status", "--short"), "")

    def test_nonphysical_and_untrusted_library_modes_do_not_fall_back(self):
        d = self.fx.make()
        tip = fx.git(d, "rev-parse", "HEAD")
        self.fx.plan("sample", "--from-library", tip, error=True)
        self.fx.plan("--all", "--personal-peer", "--from-library", tip, error=True)
        self.fx.plan(
            "sample", "--personal-peer", "--working-file", "SKILL.md", error=True
        )
        self.fx.plan(
            "sample",
            "--personal-peer",
            "--from-library",
            tip,
            "--extra",
            "sample:file",
            error=True,
        )

    def test_stale_resolution_not_imported_even_when_parents_are_unchanged(self):
        self.diverge()
        work = self.workspace()
        self.finish(work)
        args = ("sample", "--resolved", str(work))
        plan = self.fx.plan(*args)
        (work / "another").touch()
        fx.git(work, "add", "another")
        fx.git(work, "commit", "-q", "--amend", "--no-edit")
        self.fx.apply(plan, *args, "--confirm", "sample", error=True)
        self.assertEqual(fx.git(self.local, "rev-parse", "HEAD"), self.here)
