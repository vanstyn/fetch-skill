"""Cold-start the installed entry point with disposable Hermes launchers."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

LAUNCH = Path(__file__).resolve().parents[1] / "launch.py"


class RuntimeDiscovery(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.bin = self.home / ".local/bin"
        self.bin.mkdir(parents=True)
        self.cli = self.bin / "hermes"
        self.env = {
            "HOME": str(self.home),
            "HERMES_HOME": str(self.home / "profile with spaces"),
            "PATH": str(self.bin) + os.pathsep + os.defpath,
            "TMPDIR": str(self.home),
            "PYTHONPATH": "not-for-discovery",
            "SSH_AUTH_SOCK": "not-for-discovery",
        }

    def tool(self, path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        path.chmod(0o700)

    def invoke(self, *args):
        return subprocess.run(
            [sys.executable, "-I", "-B", LAUNCH, *args],
            check=False,
            env=self.env,
            cwd=self.home,
            text=True,
            capture_output=True,
            timeout=15,
        )

    def desktop(self):
        payload = self.home / "Sample App.app/Contents/Resources/agent-payload"
        core = payload / "hermes-agent"
        core.mkdir(parents=True)
        (core / "hermes_bootstrap.py").touch()
        (payload / "manifest.json").touch()
        (payload / "venv").mkdir()
        (payload / "venv/pyvenv.cfg").touch()
        wrapper = payload / "bin/hermes"
        self.tool(
            wrapper,
            '''[ -z "${PYTHONPATH-}${SSH_AUTH_SOCK-}" ]
[ "$1" = --version ] || exit 2
printf 'Install directory: %s\\n' "$HOME/Sample App.app/Contents/Resources/agent-payload/hermes-agent"''',
        )
        self.cli.symlink_to(wrapper)
        interpreter = payload / "tools/python/bin/python3"
        self.tool(
            interpreter,
            '''[ "$1" = -I ] && [ "$2" = -B ] && [ "$4" = --runtime ] || exit 3
[ "$5" = "$HOME/Sample App.app/Contents/Resources/agent-payload/hermes-agent" ]
[ "$HERMES_HOME" = "$HOME/profile with spaces" ]
[ -z "${PYTHONPATH-}${SSH_AUTH_SOCK-}" ]
printf '%s\\n' "$0" "$6" "$7"''',
        )
        python = payload / "venv/bin/python"
        python.parent.mkdir()
        python.symlink_to(interpreter)
        return python

    def test_desktop_wrapper_uses_its_own_virtual_environment(self):
        python = self.desktop()
        r = self.invoke("compare", "--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [str(python), "compare", "--help"])
        self.assertEqual(r.stderr, "")

    def test_user_launcher_in_noninteractive_shell(self):
        python = self.desktop()
        self.env["PATH"] = os.defpath
        r = self.invoke("inspect", "--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines(), [str(python), "inspect", "--help"])

    def test_path_wins_over_user_install(self):
        self.desktop()
        (self.home / "hermes_bootstrap.py").touch()
        preferred = self.home / "preferred"
        self.env["PATH"] = str(preferred) + os.pathsep + self.env["PATH"]
        self.tool(
            preferred / "hermes",
            """case "$1" in
--version) printf 'Install directory: %s\\n' "$HOME" ;;
--print-runtime-command) printf '["%s/python", "-I"]\\n' "$HOME" ;;
*) exit 1 ;;
esac""",
        )
        self.tool(self.home / "python", 'printf "preferred\\n"')
        r = self.invoke("inspect", "--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "preferred\n")

    def diagnostic(self):
        r = self.invoke("compare", "--help")
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "")
        self.assertIn("fetch-skill:", r.stderr)
        self.assertIn("references/operations.md", r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertNotIn("untrusted-detail", r.stderr)

    def test_bad_source_launcher_does_not_try_neighboring_python(self):
        self.tool(self.home / "venv/bin/python", "echo untrusted-detail")
        (self.home / "hermes_bootstrap.py").touch()
        for response in (
            "exit 2",
            "echo untrusted-detail",
            "echo '[]'",
            "echo '{}'",
            "echo '[null]'",
            "echo '\"/bin/sh\"'",
            "echo '[\"relative\"]'",
            "echo '[\"/absent/untrusted-detail\"]'",
        ):
            with self.subTest(response=response):
                self.tool(
                    self.cli,
                    """if [ "$1" = --version ]; then
  printf 'Install directory: %s\\n' "$HOME"; exit 0
fi
echo untrusted-detail >&2
"""
                    + response,
                )
                self.diagnostic()

    def test_missing_or_wrong_installation(self):
        self.env["PATH"] = str(self.home / "empty") + os.pathsep + "."
        self.tool(self.home / "hermes", "echo untrusted-detail")
        self.diagnostic()
        self.tool(self.cli, "printf 'Install directory: relative\\n'")
        self.diagnostic()
        self.tool(self.cli, "exit 1")
        self.diagnostic()

    def test_desktop_requires_matching_bundle_and_contained_venv(self):
        python = self.desktop()
        target = python.resolve()
        python.unlink()
        self.diagnostic()
        outside = self.home / "outside"
        self.tool(outside, "echo untrusted-detail")
        python.symlink_to(outside)
        self.diagnostic()
        python.unlink()
        python.symlink_to(target)
        cfg = python.parents[1] / "pyvenv.cfg"
        cfg.unlink()
        cfg.symlink_to(outside)
        self.diagnostic()
        cfg.unlink()
        cfg.touch()
        (self.home / "hermes_bootstrap.py").touch()
        self.tool(self.cli.resolve(), '''printf 'Install directory: %s\\n' "$HOME"''')
        self.diagnostic()
