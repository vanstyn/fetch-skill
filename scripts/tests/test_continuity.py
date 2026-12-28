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
        self.assertEqual(row["action"], "UPDATE_FILES")
        self.assertEqual(row.get("new_decisions"), ["read-only"])
        self.assertEqual(row["links"], {})
        self.assertTrue(row["review_required"])
        self.assertEqual(row["transfer"]["decisions"][0]["claims"]["linux"], "untested")
        self.assertNotIn("preview only", json.dumps(plan))
        self.fx.apply(plan, "sample", error=True)
        self.assertFalse((dest / NOTES).exists())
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

    def test_browser_dependency_demands_a_matrix_not_an_os_guess(self):
        self.fx.make(meta="depends_on: [browser-kit]\n")
        kit = self.fx.make("browser-kit", meta="platforms: [macos, linux]\n")
        (kit / "scripts").mkdir()
        (kit / "scripts/runner.py").write_text(
            "from camoufox.sync_api import Camoufox\n# Playwright proxy headless=False\n# osascript\n"
        )
        (kit / "scripts/requirements.txt").write_text("camoufox\n")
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
