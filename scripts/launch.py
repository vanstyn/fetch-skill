"""Run in the installed Hermes runtime without adding packages to the profile."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

USAGE = """fetch-skill: compare or pull on this receiver. No push.
  launch.py compare NAME|--all URI [options]    read only
  launch.py inspect NAME|--all URI [options]    review a pull plan
  launch.py pull NAME|--all URI [options]       inspect unless approved
  launch.py pull NAME|--all URI --approve ID --select NAMES [options]
  launch.py --test                              disposable fixtures

URI: https://github.com/OWNER/REPO.git, git@github.com:OWNER/REPO.git,
ssh://user@host/path/repo.git, file:///absolute/repo or user@host:/path.
For namespaces deeper than OWNER/REPO, use ssh:// instead of SCP syntax.
Use --host HOST for a Hermes peer, --source PATH for a local directory.
Use compare --help or inspect --help for the mode-specific flags."""


def locator(value):
    """Only the compact form requires a full locator. Do not guess a local path."""
    if not value.isprintable() or any(c in value for c in "?#\\"):
        return False
    path = unquote(value.split(":", 1)[-1])
    if not path.isprintable() or {".", ".."}.intersection(path.split("/")):
        return False
    if "://" not in value:
        # Require user@ so a malformed URI like file:/path cannot target an SSH host.
        return bool(
            re.fullmatch(
                r"[\w][\w.-]*@[\w][\w.-]*:(?:/|~/)[^\n]+|git@[\w][\w.-]*:[\w.-]+/[\w.-]+",
                value,
                re.ASCII,
            )
        )
    try:
        u = urlsplit(value)
        port = u.port
    except ValueError:
        return False
    if u.scheme == "file":
        return (
            u.netloc in ("", "localhost") and u.path.startswith("/") and len(u.path) > 1
        )
    if (
        u.scheme not in ("https", "ssh", "http")
        or not u.hostname
        or port == 0
        or not u.path.strip("/")
        or u.password is not None
        or (u.username is not None and u.scheme != "ssh")
        or not re.fullmatch(r"(?:\w[\w.-]*@)?\w[\w.-]*(?::\d+)?", u.netloc, re.ASCII)
        or any(c.isspace() for c in value)
    ):
        return False
    if u.hostname.lower().rstrip(".") in ("github.com", "www.github.com"):
        return bool(re.fullmatch(r"/[\w.-]+/[\w.-]+/?", u.path, re.ASCII))
    return True


def dispatch(argv):
    """Map an explicit verb to a fixed engine. Never parse natural language here."""
    if not argv or argv[0] not in ("compare", "inspect", "pull"):
        raise SystemExit(USAGE)
    mode, *args = argv
    if (
        len(args) >= 2
        and not args[1].startswith("-")
        and (args[0] == "--all" or not args[0].startswith("-"))
    ):
        directory = "://" not in args[1] and args[1].partition(":")[2].startswith(
            ("/", "~/")
        )
        forbidden = {"--host", "--source", "--hermes-home", "--user"}
        if directory:
            forbidden.add("--subdir")
        else:
            forbidden.update(
                {"--port", "--personal-peer", "--extra", "--review-baseline"}
            )
        if not locator(args[1]) or any(
            a.partition("=")[0] in forbidden for a in args[2:]
        ):
            raise SystemExit(
                "Use one full Git URI or SSH path, not a bare host or conflicting options. For a GitHub folder use the clone URL with --ref and --subdir."
            )
        args.insert(1, "--source")
    if mode == "compare":
        return "compare_skill.py", args
    if mode == "pull":
        flags = {a.split("=", 1)[0] for a in args}
        if ("--approve" in flags) != ("--select" in flags):
            raise SystemExit("Applying a plan requires both --approve and --select")
        if "--approve" not in flags:
            mode = "inspect"
    return "pull_skill.py", [mode, *args]


def start():
    scripts = Path(__file__).resolve().parent
    if sys.argv[1:] in ([], ["--help"], ["-h"]):
        print(USAGE)
        return
    if sys.argv[1:2] != ["--runtime"]:
        # Discovery uses the trusted installed CLI, never a binary in the incoming skill.
        def read(*args):
            return subprocess.check_output(["hermes", *args], text=True, timeout=30)

        core = re.search(r"^Install directory: (.+)$", read("--version"), re.MULTILINE)
        if not core:
            raise SystemExit(
                "Cannot locate Hermes. See references/operations.md and references/compare.md for direct commands."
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

    if sys.argv[3:] == ["--test"]:
        import unittest

        os.environ["PYTHONPATH"] = os.pathsep.join(
            x for x in sys.path if x and Path(x).is_dir()
        )
        tests = unittest.defaultTestLoader.discover(str(scripts / "tests"))
        sys.exit(not unittest.TextTestRunner(verbosity=2).run(tests).wasSuccessful())
    script, args = dispatch(sys.argv[3:])
    sys.argv = [str(scripts / script), *args]
    runpy.run_path(sys.argv[0], run_name="__main__")


if __name__ == "__main__":
    start()
