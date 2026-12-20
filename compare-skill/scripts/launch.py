"""Run in the installed Hermes runtime without adding packages to the profile."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path


def start():
    scripts = Path(__file__).resolve().parent
    if sys.argv[1:2] != ["--runtime"]:
        # Discovery uses the trusted installed CLI, never a binary in the incoming skill.
        def read(*args):
            return subprocess.check_output(["hermes", *args], text=True, timeout=30)

        core = re.search(r"^Install directory: (.+)$", read("--version"), re.MULTILINE)
        if not core:
            raise SystemExit(
                "Cannot locate Hermes. Use the direct runtime command in SKILL.md."
            )
        python = json.loads(read("--print-runtime-command", "--module", "site"))[0]
        if not Path(python).is_absolute():
            raise SystemExit("Expected absolute Hermes Python")
        os.execv(
            python,
            [
                python,
                "-I",
                "-B",
                str(Path(__file__).resolve()),
                "--runtime",
                core[1],
                *sys.argv[1:],
            ],
        )
    root = Path(sys.argv[2]).resolve(strict=True)
    sys.path.insert(0, str(root))
    sys._hermes_pin_default_home = True
    import runpy

    import hermes_bootstrap  # noqa: F401

    if sys.argv[3:4] == ["--test"]:
        import unittest

        os.environ["PYTHONPATH"] = os.pathsep.join(
            x for x in sys.path if x and Path(x).is_dir()
        )
        tests = unittest.defaultTestLoader.discover(str(scripts / "tests"))
        sys.exit(not unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful())
    sys.argv = [str(scripts / "compare_skill.py"), *sys.argv[3:]]
    runpy.run_path(sys.argv[0], run_name="__main__")


if __name__ == "__main__":
    start()
