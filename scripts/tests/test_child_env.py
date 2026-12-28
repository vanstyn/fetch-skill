"""Exercise child boundaries with synthetic data, never ambient credentials."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]


class ChildEnvironment(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.env = {
            "PATH": f"{self.home}{os.pathsep}{os.defpath}",
            "HOME": str(self.home),
            "TMPDIR": str(self.home),
            "HERMES_HOME": str(self.home / "profile"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": str(self.home / "fixture.config"),
            "XDG_CONFIG_HOME": str(self.home / "config"),
            "PULL_SKILL_AGENT_NAME": "Fixture Agent",
            "PULL_SKILL_MODEL_CORE": "Example4",
            "SSH_AUTH_SOCK": str(self.home / "fake.sock"),
            "GIT_DIR": "unrelated",
            "GIT_CONFIG_COUNT": "12",
            "PYTHONPATH": "unrelated",
            "UNRELATED_CANARY": "synthetic",
        }

    def tool(self, name, body):
        path = self.home / name
        path.write_text("#!/bin/sh\nset -eu\n" + body + "\n")
        path.chmod(0o700)

    def yaml_dir(self):
        import yaml

        return Path(yaml.__file__).resolve().parents[1]

    def invoke(self, *args):
        return subprocess.check_output(
            [sys.executable, "-I", "-B", *args], cwd=self.home, env=self.env, text=True
        ).splitlines()

    def test_fixtures_never_change_the_runner_home_or_git_config(self):
        import test_compare
        import test_transfer

        def context():
            return (
                os.getenv("HOME"),
                os.getenv("HERMES_HOME"),
                os.getenv("GIT_CONFIG_GLOBAL"),
            )

        before = context()
        for case in (test_transfer.Transfer(), test_compare.Compare()):
            with self.subTest(fixture=type(case).__name__):
                try:
                    case.setUp()
                    self.assertTrue(context() == before, "process environment changed")
                    env = case.env
                    self.assertTrue(
                        Path(env["GIT_CONFIG_GLOBAL"]).is_relative_to(env["HOME"])
                    )
                    self.assertNotIn("SSH_AUTH_SOCK", env)
                    self.assertNotIn("PULL_SKILL_AGENT_NAME", env)
                    self.assertNotIn("PULL_SKILL_MODEL_CORE", env)
                    self.assertEqual(env.get("HERMES_DISABLE_LAZY_INSTALLS"), "1")
                finally:
                    case.doCleanups()

    def test_discovery_and_runtime_have_different_allowlists(self):
        (self.home / "hermes_bootstrap.py").touch()
        self.env.update(
            HERMES_MANAGED_DIR="policy",
            HERMES_PLATFORM="console",
            HERMES_SESSION_ID="fixture-id",
        )
        self.tool(
            "hermes",
            r"""
[ -z "${UNRELATED_CANARY-}${GIT_DIR-}${GIT_CONFIG_GLOBAL-}${PYTHONPATH-}${PULL_SKILL_AGENT_NAME-}${PULL_SKILL_MODEL_CORE-}${SSH_AUTH_SOCK-}" ] || exit 42
[ "$HERMES_HOME" = "$HOME/profile" ]
case "$1" in
    --version) printf 'Install directory: %s\n' "$HOME" ;;
    --print-runtime-command) printf '["%s/runtime"]\n' "$HOME" ;;
    *) exit 43 ;;
esac
""",
        )
        self.tool(
            "runtime",
            r"""
[ -z "${UNRELATED_CANARY-}${GIT_DIR-}${GIT_CONFIG_COUNT-}${PYTHONPATH-}" ] || exit 44
[ "$HERMES_HOME" = "$HOME/profile" ]
if [ "$6" != --test ]; then
    [ "$GIT_CONFIG_GLOBAL" = "$HOME/fixture.config" ]
    [ "$GIT_CONFIG_NOSYSTEM" = 1 ] && [ "$XDG_CONFIG_HOME" = "$HOME/config" ]
    [ "$HERMES_SESSION_ID" = fixture-id ] || exit 48
    [ "$HERMES_MANAGED_DIR" = policy ] && [ "$HERMES_PLATFORM" = console ]
fi
if [ "$6" = inspect ]; then [ "$PULL_SKILL_AGENT_NAME" = 'Fixture Agent' ]; fi
case "$6" in
    inspect|pull) [ "$PULL_SKILL_MODEL_CORE" = 'Example4' ] ;;
    *) [ -z "${PULL_SKILL_MODEL_CORE-}" ] ;;
esac
if [ -n "${SSH_AUTH_SOCK-}" ]; then echo agent; else echo local; fi
""",
        )
        for args, expected in (
            (("--test",), "local"),
            (("inspect", "eg", "--source", "/local"), "local"),
            (
                (
                    "pull",
                    "eg",
                    "--source",
                    "/local",
                    "--approve",
                    "id",
                    "--select",
                    "eg",
                ),
                "local",
            ),
            (("compare", "eg", "--source", "folder:local"), "local"),
            (("compare", "eg", "https://fixture.invalid/repo"), "local"),
            (("compare", "eg", "--return-host", "peer", "--source=/local"), "local"),
            (("inspect", "eg", "--host=peer"), "agent"),
            (("compare", "eg", "--host", "peer"), "agent"),
            (("compare", "eg", "--source=ssh://user@host/repo"), "agent"),
            (("inspect", "eg", "git@host:owner/repo"), "agent"),
        ):
            with self.subTest(args=args):
                self.assertEqual(self.invoke(SCRIPTS / "launch.py", *args), [expected])

    def test_opt_in_global_author_and_model_committer(self):
        import engine
        import test_transfer as fx

        fixture = fx.Transfer()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        repo = fixture.make()
        fx.git(repo, "config", "user.name", "Repository Owner")
        fx.git(repo, "config", "user.email", "local@example.invalid")
        for core in ("Model-1.2", "Example4"):
            fixture.env["PULL_SKILL_MODEL_CORE"] = core
            (repo / "change").write_text(core)
            fx.git(repo, "add", "change")
            engine.save(repo, "receiver change\n\nPull-Skill-Scope: local")
            self.assertEqual(
                fx.git(repo, "log", "-1", "--format=%B"),
                f"[AI] receiver change\n\nPull-Skill-Scope: local\nCo-Authored-By: Hermes/{core}",
            )
            self.assertEqual(
                fx.git(repo, "log", "-1", "--format=%an|%ae|%cn|%ce"),
                f"Fixture User|fixture@example.invalid|Fixture User (Hermes/{core})|",
            )
        for value in ("Model-1.2-variant", "org/private", "Example4 35B", ""):
            fixture.env["PULL_SKILL_MODEL_CORE"] = value
            with self.assertRaises(engine.Stop):
                engine.git(repo, "var", "GIT_COMMITTER_IDENT", person=True)
        del fixture.env["PULL_SKILL_MODEL_CORE"]
        fixture.env["PULL_SKILL_AGENT_NAME"] = "Legacy Agent"
        (repo / "change").write_text("plain")
        fx.git(repo, "add", "change")
        engine.save(repo, "ordinary receiver")
        self.assertEqual(fx.git(repo, "log", "-1", "--format=%B"), "ordinary receiver")
        self.assertIn(
            "Legacy Agent <local@example.invalid>",
            engine.text(repo, "var", "GIT_COMMITTER_IDENT", person=True),
        )

    def test_strict_ssh_options_apply_to_the_git_fallback(self):
        from unittest.mock import patch

        import test_transfer

        fixture = test_transfer.Transfer()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        import engine
        import sources

        with patch.object(engine, "command") as command:
            engine.git(fixture.base, "ls-remote", "--", "ssh://fixture/repo")
        options = command.call_args.kwargs["env"]["GIT_SSH_COMMAND"].split()
        self.assertEqual(options, sources.SSH)
        for flag in (
            "BatchMode=yes",
            "StrictHostKeyChecking=yes",
            "ForwardAgent=no",
            "ForwardX11=no",
            "ClearAllForwardings=yes",
        ):
            self.assertIn("-o" + flag, options)

    def test_git_and_probes_withhold_unrelated_settings(self):
        self.tool("git", REPORT)
        self.tool("ssh", "exec sh -s")
        lines = self.invoke(__file__, "--probe", self.yaml_dir())
        local = "git-config|no-agent|clean"
        remote = "no-config|agent|clean"
        self.assertEqual(lines[:3], [local] * 3)  # Git, shell, bounded shell
        self.assertEqual(lines[3:5], [remote] * 2)  # both SSH shell paths
        self.assertEqual(lines[5:], [local, local, "git-config|agent|clean"])


# Check presence only, never print values. SSH and Git are local PATH doubles.
REPORT = r"""
config=no-config
if [ "${GIT_CONFIG_GLOBAL-}" = "$HOME/fixture.config" ] &&
   [ "${GIT_CONFIG_NOSYSTEM-}" = 1 ] && [ "${XDG_CONFIG_HOME-}" = "$HOME/config" ]; then
    config=git-config
fi
agent=no-agent
if [ "${SSH_AUTH_SOCK-}" = "$HOME/fake.sock" ]; then agent=agent; fi
state=clean
if [ -n "${UNRELATED_CANARY-}${GIT_DIR-}${GIT_CONFIG_COUNT-}${PYTHONPATH-}${PULL_SKILL_AGENT_NAME-}${PULL_SKILL_MODEL_CORE-}${HERMES_HOME-}" ]; then
    state=leaked
fi
printf '%s|%s|%s\n' "$config" "$agent" "$state"
"""


if __name__ == "__main__" and sys.argv[1:2] == ["--probe"]:
    sys.path[:0] = [str(SCRIPTS), sys.argv[2]]
    import engine
    import sources

    print(engine.text(Path.cwd(), "status"))
    for ssh in ([], [*sources.SSH, "fixture"]):
        for limit in (None, 256):
            print(sources.shell(REPORT, ssh=ssh, max_bytes=limit).decode().strip())
    for url in ("file:///fixture", "https://fixture.invalid/repo", "git@fixture:repo"):
        print(engine.text(Path.cwd(), "ls-remote", "--", url, ssh=sources.SSH))
