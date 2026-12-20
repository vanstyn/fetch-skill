"""Exercise retention and OS decisions in disposable, independent histories."""

import json
import unittest

import test_transfer as fx

NOTES = "references/transfer-notes.md"


def entry(name, rev, kind="rewrite", key="read-only"):
    return f"""## {key} | {kind} | {name} | {rev}
Original: The prototype left the final action unspecified.
Owner input: The reviewing owner requested preview only, not submission.
Decision: Separate the rendering path from delivery.
Differences: No submission or implicit login. {"Lo" + "ad"} `obsolete` was historical advice.
Return: Keep both or migrate callers after separate review; no implicit replacement.
macOS: partial - rendering fixture only; UI not exercised.
Linux: untested - no desktop runner.
Windows: unsupported - native launcher not ported.
"""


class Continuity(unittest.TestCase):
    def test_enclosing_diagnosis_is_scoped_and_never_a_transfer(self):
        lib = self.fx.A / "skills"
        d = self.fx.make(
            "group/sample",
            git_repo=False,
            meta="version: 0.1\nplatforms: [macos]\n",
            body="Use ~/separate-tools with work/runner.py and work/render.py. Use pdfinfo.",
        )
        fx.git(lib, "init", "-q", "-b", "main")
        base = fx.commit(lib)
        (d / "SKILL.md").write_text("LOCAL DRAFT NOT IN GIT")
        (d / "private.txt").write_text("private contents")
        (lib / "sibling").write_text("not requested")
        args = ("sample", "--diagnose-enclosing")
        normal = self.fx.plan("sample")["rows"]["sample"]
        self.assertNotIn("enclosing", normal)
        report = self.fx.plan(*args)
        row = report["rows"]["sample"]
        self.assertEqual(row["action"], "BLOCKED")
        details = row["enclosing"]
        self.assertEqual(details["revision"], base)
        self.assertEqual(details["subdir"], "group/sample")
        self.assertEqual(details["version"], "0.1")
        self.assertEqual(
            details["status"], {"untracked": 1, "unstaged": 1, "staged": 0}
        )
        self.assertEqual(details["transfer"]["external_program_hints"], 2)
        self.assertIn("external-project", details["transfer"]["signals"])
        self.assertIn("poppler", details["transfer"]["signals"])
        for word in ["private.txt", "LOCAL DRAFT", "sibling", "separate-tools"]:
            self.assertNotIn(word, json.dumps(report))
        self.fx.apply(report, *args, error=True)
        self.assertFalse((self.fx.B / "skills/group/sample").exists())
        self.fx.plan("--all", "--diagnose-enclosing", error=True)

    def test_enclosing_rejects_bad_prefix_before_reading_blob(self):
        import os
        import shutil
        from unittest.mock import patch

        lib = self.fx.A / "skills"
        paths = [
            self.fx.make(f"{category}/sample", git_repo=False)
            for category in ("a/b", "Upper", "_group", "x" * 65, "bad\ngroup", "café")
        ]
        fx.git(lib, "init", "-q", "-b", "main")
        fx.commit(lib)
        wrapper = self.fx.base / "git"
        wrapper.write_text(
            '#!/bin/sh\nexport GIT_TRACE="$HOME/trace"\nexec "$REAL_GIT" "$@"\n'
        )
        wrapper.chmod(0o700)
        trace = self.fx.base / "trace"
        with patch.dict(
            os.environ,
            REAL_GIT=shutil.which("git"),
            PATH=str(self.fx.base) + os.pathsep + os.environ["PATH"],
        ):
            for path in paths:
                with self.subTest(path=path):
                    trace.write_text("")
                    self.fx.plan(
                        "sample", "--diagnose-enclosing", source=path, error=True
                    )
                    commands = trace.read_text()
                    self.assertIn("--show-prefix", commands)
                    self.assertNotIn("cat-file", commands)

    def test_diagnostic_ssh_double_never_reads_overlay_or_git_url(self):
        import os
        from unittest.mock import patch

        lib = self.fx.A / "skills"
        self.fx.make("sample", git_repo=False, meta="version: 1.0\n")
        fx.git(lib, "init", "-q", "-b", "main")
        fx.commit(lib)
        ssh = self.fx.base / "ssh"
        ssh.write_text('#!/bin/sh\nfor last do :; done\nexec sh -c "$last"\n')
        ssh.chmod(0o700)
        args = (
            "sample",
            "--diagnose-enclosing",
            "--host",
            "fixture",
            "--hermes-home",
            str(self.fx.A),
        )
        with patch.dict(
            os.environ, PATH=str(self.fx.base) + os.pathsep + os.environ["PATH"]
        ):
            row = self.fx.plan(*args)["rows"]["sample"]
            self.assertEqual(row["enclosing"]["version"], "1.0")
            self.assertIsNone(row["enclosing"]["transfer"]["decisions"])
            fx.git(lib, "branch", "pull-skill/shared")
            self.fx.plan(*args, error=True)
        err = self.fx.plan(
            "sample", "--diagnose-enclosing", source=lib.as_uri(), error=True
        )
        self.assertIn("not a Git endpoint", err["error"])

    def setUp(self):
        self.fx = fx.Transfer()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()

    def test_owner_decisions_travel_without_implied_dependencies(self):
        src = self.fx.make()
        first = fx.git(src, "rev-parse", "HEAD")
        self.fx.sync("sample")
        dest = self.fx.B / "skills/sample"
        (src / "references").mkdir()
        (src / NOTES).write_text(entry("sample", first))
        fx.commit(src)
        plan = self.fx.plan("sample", "--review")
        row = plan["rows"]["sample"]
        self.assertEqual(row["action"], "FAST_FORWARD")
        self.assertEqual(row.get("new_decisions"), ["read-only"])
        self.assertEqual(row["links"], {})
        self.assertTrue(row["review_required"])
        self.assertEqual(row["transfer"]["decisions"][0]["claims"]["linux"], "untested")
        self.assertNotIn("preview only", json.dumps(plan))
        self.fx.apply(plan, "sample", error=True)
        self.assertEqual(fx.git(dest, "rev-parse", "HEAD"), first)
        self.fx.apply(plan, "sample", "--confirm", "sample")
        self.assertEqual((src / NOTES).read_bytes(), (dest / NOTES).read_bytes())
        self.assertEqual(self.fx.plan("sample")["rows"]["sample"]["new_decisions"], [])

    def test_non_lf_separators_cannot_hide_an_intent_decision(self):
        import continuity
        import engine as e

        platform = entry("sample", "a" * 40, "platform", "coverage")
        intent = entry("sample", "b" * 40, "intent", "change")
        parsed = continuity.decisions({NOTES: (False, (platform + intent).encode())})
        self.assertEqual(parsed["change"]["kind"], "intent")
        for sep in ("\r", "\v", "\f", "\x85", "\u2028", "\u2029"):
            with self.subTest(sep=sep):
                text = platform.rstrip("\n") + sep + intent.replace("\n", sep)
                with self.assertRaisesRegex(e.Stop, "LF"):
                    continuity.decisions({NOTES: (False, text.encode())})

    def test_rewritten_or_erased_decision_cannot_fast_forward(self):
        src = self.fx.make()
        first = fx.git(src, "rev-parse", "HEAD")
        (src / "references").mkdir()
        (src / NOTES).write_text(entry("sample", first))
        fx.commit(src)
        self.fx.sync("sample", "--confirm", "sample")
        (src / NOTES).write_text(
            entry("sample", first).replace("preview only", "upload")
        )
        fx.commit(src)
        self.assertIn(
            "decision removed", self.fx.plan("sample")["rows"]["sample"]["reason"]
        )
        (src / NOTES).unlink()
        fx.commit(src)
        self.assertEqual(self.fx.plan("sample")["rows"]["sample"]["action"], "BLOCKED")

    def test_dirty_preservation_cannot_discard_a_local_decision(self):
        self.fx.make()
        self.fx.sync("sample")
        dest = self.fx.B / "skills/sample"
        (dest / "references").mkdir()
        (dest / NOTES).write_text(entry("sample", fx.git(dest, "rev-parse", "HEAD")))
        fx.commit(dest)
        (dest / NOTES).unlink()
        row = self.fx.plan("sample", "--commit-local", "sample")["rows"]["sample"]
        self.assertEqual(row["action"], "BLOCKED")
        self.assertIn("decision", row["reason"])

    def test_browser_dependency_demands_a_matrix_not_an_os_guess(self):
        self.fx.make(meta="depends_on: [browser-kit]\n")
        kit = self.fx.make("browser-kit", meta="platforms: [macos, linux]\n")
        (kit / "runner.py").write_text(
            "from camoufox.sync_api import Camoufox\n# Playwright proxy headless=False\n# osascript\n"
        )
        (kit / "requirements.txt").write_text("camoufox\n")
        fx.commit(kit)
        rows = self.fx.plan("sample")["rows"]
        row = rows["browser-kit"]
        self.assertTrue(row["review_required"])
        env = row["transfer"]
        self.assertTrue(env["notes_needed"])
        self.assertTrue(
            {
                "camoufox",
                "playwright",
                "proxy",
                "interactive",
                "macos",
                "package-manifest",
            }
            <= set(env["signals"])
        )
        self.assertEqual(env["matrix"]["windows"], "excluded")
        self.assertEqual(env["matrix"]["linux"], "declared_unverified")
        self.assertEqual(rows["sample"]["dependency_review"], ["browser-kit"])

    def test_bare_names_and_incompatible_declarations(self):
        import sys

        os_name = {"darwin": "macos", "win32": "windows"}.get(
            sys.platform, sys.platform
        )
        src = self.fx.make(meta="platforms: " + os_name + "\n")
        row = self.fx.plan("sample")["rows"]["sample"]
        self.assertEqual(row["action"], "INSTALL")
        self.assertEqual(row["transfer"]["receiver"], os_name)
        (src / "SKILL.md").write_text(
            (src / "SKILL.md")
            .read_text()
            .replace("platforms: " + os_name, "platforms: [windows]")
        )
        fx.commit(src)
        row = self.fx.plan("sample")["rows"]["sample"]
        self.assertEqual(row["action"], "BLOCKED")
        self.assertEqual(row["transfer"]["matrix"][os_name], "excluded")

    def test_same_os_notes_are_reviewable_committed_and_round_trip(self):
        import pathlib

        src = self.fx.make(body="Use the interactive browser, Camoufox and a proxy.")
        tip = fx.git(src, "rev-parse", "HEAD")
        target = self.fx.B / "skills/sample"
        args = ("sample", "--document-platform", "sample")
        plan = self.fx.plan(*args, "--review")
        row = plan["rows"]["sample"]
        self.assertEqual(row["action"], "DOCUMENTED")
        draft = (pathlib.Path(plan["review"]) / "sample" / NOTES).read_text()
        self.assertIn("camoufox", draft)
        self.assertIn("Linux: untested", draft)
        self.assertIn("Windows: untested", draft)
        self.assertIn("macOS: untested", draft)
        self.assertNotIn(str(self.fx.base), draft)
        self.assertNotIn("camoufox", (src / "SKILL.md").read_text())
        self.fx.apply(plan, *args, error=True)
        self.assertFalse(target.exists())
        self.fx.apply(plan, *args, "--confirm", "sample")
        self.assertEqual((target / NOTES).read_text(), draft)
        self.assertEqual(fx.git(target, "rev-parse", "HEAD^"), tip)
        self.assertFalse((src / NOTES).exists())
        self.assertEqual(self.fx.plan(*args)["rows"]["sample"]["action"], "LOCAL_AHEAD")
        back = self.fx.plan("sample", source=self.fx.B, target=self.fx.A)
        self.assertEqual(back["rows"]["sample"]["action"], "FAST_FORWARD")
        self.fx.apply(
            back, "sample", "--confirm", "sample", source=self.fx.B, target=self.fx.A
        )
        self.assertEqual((src / NOTES).read_text(), draft)
        self.assertEqual(
            (src / "SKILL.md").read_bytes(), (target / "SKILL.md").read_bytes()
        )

    def test_decision_record_is_not_a_supplement(self):
        import engine as e
        import supplements

        with self.assertRaises(e.Stop):
            supplements.parse(["sample:" + NOTES])

    def test_explicit_replacement_points_to_a_private_review_not_a_redirect(self):
        a = self.fx.make("original", self.fx.B)
        rev = fx.git(a, "rev-parse", "HEAD")
        new = self.fx.make("preview")
        (new / "references/supersedes").mkdir(parents=True)
        (new / NOTES).write_text(entry("original", rev, "split"))
        notice = {
            "schema": 1,
            "prototype": "original",
            "replacement": "preview",
            "revision": rev,
        }
        (new / "references/supersedes/original.json").write_text(json.dumps(notice))
        fx.commit(new)
        report = self.fx.plan("original")
        self.assertEqual(set(report["rows"]), {"original"})
        row = report["rows"]["original"]
        self.assertEqual(row["successors"], ["preview"])
        self.assertEqual(row.get("review_reference"), NOTES)
        self.assertFalse((self.fx.B / "skills/preview").exists())
        self.assertEqual(fx.git(a, "rev-parse", "HEAD"), rev)
        notice["revision"] = "a" * 40
        (new / "references/supersedes/original.json").write_text(json.dumps(notice))
        fx.commit(new)
        self.assertEqual(
            self.fx.plan("preview")["rows"]["preview"]["action"], "BLOCKED"
        )
