"""The complete unmodified distribution must pass the real community policy."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import test_transfer as fx


class Community(unittest.TestCase):
    def test_clean_profiles_have_no_publisher_exceptions(self):
        import json
        from unittest.mock import patch

        import engine
        import policy

        with (
            TemporaryDirectory() as home,
            patch("hermes_constants.get_hermes_home", return_value=Path(home)),
        ):
            self.assertEqual(policy.local_receipts(), {})
            state = Path(home) / "pull-skill"
            state.mkdir(mode=0o700)
            path = state / "reviewed.json"
            entry = [
                "sample",
                "tests/sample.py",
                engine.digest(b"fixture"),
                "embedded_private_key",
            ]
            path.write_text(json.dumps([entry]))
            path.chmod(0o600)
            self.assertEqual(
                policy.local_receipts(), {tuple(entry[:2]): tuple(entry[2:])}
            )
            path.chmod(0o644)
            with self.assertRaises(engine.Stop):
                policy.local_receipts()
            path.chmod(0o600)
            path.write_text(json.dumps([entry[:3] + ["inline_shell_exec"]]))
            with self.assertRaises(engine.Stop):
                policy.local_receipts()
            path.rename(state / "linked")
            path.symlink_to(state / "linked")
            with self.assertRaises(engine.Stop):
                policy.local_receipts()

    def test_full_package(self):
        import engine
        from tools.skills_guard import scan_skill, should_allow_install

        with TemporaryDirectory() as d:
            p = Path(d) / "fetch-skill"
            p.mkdir()
            engine.materialize(p, engine.inventory(fx.SCRIPTS.parent))
            scan = scan_skill(p, source="github", trust_level="community")
            self.assertEqual(
                scan.verdict,
                "safe",
                [
                    (f.file, f.line, f.pattern_id)
                    for f in scan.findings
                    if f.severity in ("high", "critical")
                ],
            )
            self.assertTrue(should_allow_install(scan, force=False)[0])

    def test_patterns_discriminate_syntax_from_real_actions(self):
        import continuity
        import policy
        import supplements

        self.assertTrue(continuity.SIGNALS["linux"].search(b"/proc/" + b"self/stat"))
        self.assertTrue(continuity.SIGNALS["linux"].search(b"/proc/" + b"123/status"))
        self.assertFalse(continuity.SIGNALS["linux"].search(b"/proc/project/readme"))
        self.assertFalse(supplements._eligible("references/env.txt"))
        self.assertFalse(supplements._eligible("references/auth.csv"))
        self.assertTrue(supplements._eligible("references/envelope.txt"))
        self.assertTrue(policy.inline_commands("Run " + "!" + "`date` for a timestamp"))
        self.assertFalse(policy.inline_commands("ordinary `date` example"))
        self.assertFalse(policy.inline_commands("!" + "`spans\nlines`"))
