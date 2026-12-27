"""Run both operations from a single package in artificial homes."""

import json
import subprocess
import sys
import unittest
from pathlib import Path

import test_transfer as fx

S = fx.SCRIPTS
ROOT = S.parent


class Fetch(unittest.TestCase):
    def setUp(self):
        self.fx = fx.Transfer()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)

    def invoke(self, *argv):
        # Exercise the same dispatch as launch.py after the installed interpreter
        # has bootstrapped; this interpreter already has the trusted runtime.
        import launch

        script, args = launch.dispatch(list(argv))
        p = subprocess.run(
            [sys.executable, "-B", str(S / script), *args],
            check=False,
            cwd=self.fx.base,
            env=self.fx.env,
            text=True,
            capture_output=True,
            timeout=60,
        )
        self.assertEqual(p.returncode, 0, (p.stdout[-400:], p.stderr[-400:]))
        return json.loads(p.stdout)

    def test_one_skill_no_companion_or_hidden_second_descriptor(self):
        import continuity
        import engine
        import policy
        import sources

        files = engine.inventory(ROOT)
        self.assertEqual(sources.parsed_header(files)[0]["name"], "fetch-skill")
        self.assertEqual([p for p in files if p.endswith("SKILL.md")], ["SKILL.md"])
        self.assertEqual(policy.links(files), {})
        self.assertGreaterEqual(
            set(continuity.decisions(files)), {"comparison-v1", "review-v1"}
        )
        for old in ("compare-skill", "pull-skill"):
            record = json.loads(files[f"references/supersedes/{old}.json"][1])
            self.assertEqual(record["replacement"], "fetch-skill")
            self.assertEqual(record["prototype"], old)

    def test_uri_compare_then_inspect_then_approved_pull(self):
        repo = self.fx.make()
        # This fixture includes spaces. Preserve the Git file URI verbatim.
        uri = repo.as_uri()
        dest = self.fx.B / "skills/sample"
        comp = self.invoke("compare", "sample", uri)
        self.assertEqual(comp["counts"], {"REMOTE_ONLY": 1})
        self.assertFalse(dest.exists())
        flags = ("--layout", "independent")
        plan = self.invoke("pull", "sample", uri, *flags)
        self.assertEqual(plan["rows"]["sample"]["action"], "INSTALL")
        self.assertNotIn("status", plan)
        self.assertFalse(dest.exists())
        self.assertEqual(
            plan["id"], self.invoke("inspect", "sample", uri, *flags)["id"]
        )
        result = self.invoke(
            "pull", "sample", uri, *flags, "--approve", plan["id"], "--select", "sample"
        )
        self.assertEqual(result["status"], "COMMITTED")
        self.assertEqual(
            fx.git(repo, "rev-parse", "HEAD"), fx.git(dest, "rev-parse", "HEAD")
        )
        self.assertEqual(
            self.invoke("compare", "sample", uri)["counts"], {"IDENTICAL": 1}
        )

    def test_directory_ssh_shorthand_not_silently_git_only(self):
        self.fx.make()
        helper = self.fx.base / "ssh"
        helper.write_text('#!/bin/sh\nfor last do :; done\nexec sh -c "$last"\n')
        helper.chmod(0o700)
        location = "operator@fixture:" + str(self.fx.A / "skills")
        with fx.tools(self.fx.env):
            report = self.invoke("compare", "sample", location)
            self.assertEqual(report["transport"], "ssh")
            self.assertEqual(report["rows"]["sample"]["remote"]["state"], "CLEAN")
            self.assertEqual(
                self.invoke("inspect", "--all", location)["rows"]["sample"]["action"],
                "INSTALL",
            )

    def test_compact_ssh_directory_requires_explicit_user(self):
        import launch

        for uri in (
            "file:/private/repo",
            "https:/github.com/owner/repo.git",
            "ssh:/host/path",
            "host:/path",
            "host:~/path",
        ):
            with self.subTest(uri=uri), self.assertRaises(SystemExit):
                launch.dispatch(["compare", "sample", uri])
        for flag, value in (("--source", "host:/path"), ("--host", "host")):
            self.assertEqual(
                launch.dispatch(["compare", "sample", flag, value]),
                ("compare_skill.py", ["sample", flag, value]),
            )

    def test_full_locator_and_mode_boundaries(self):
        import launch

        for uri in (
            "https://github.com/owner/repo.git",
            "git@github.com:owner/repo.git",
            "ssh://user@host:2222/path/pkg.git",
            "user@host:/path",
            "user@host:~/.hermes/skills",
            "file:///public/repo",
        ):
            self.assertEqual(
                launch.dispatch(["compare", "example", uri]),
                ("compare_skill.py", ["example", "--source", uri]),
            )
        for args in (
            ["compare", "example", "host"],
            ["pull", "sample", "other:relative"],
            ["compare", "sample", "https://github.com/org/pkg", "--host", "evil"],
            ["inspect", "sample", "git@github.com:a/b.git", "--source=/other"],
            ["push", "example", "file:///repo"],
            ["compare", "sample", "https://github.com/org/repo?query"],
            ["compare", "sample", "https://github.com/org/repo/tree/main/path"],
            ["compare", "sample", "ssh://dev@peer:2222/path", "--port", "23"],
            ["compare", "sample", "https://github.com/org/repo", "--user", "bob"],
            ["pull", "sample", "user@host:/some/path", "--hermes-home", "/other"],
            ["compare", "sample", "user@host:/some/path", "--subdir", "other"],
            ["compare", "sample", "https://github.com/../repo.git"],
            ["compare", "sample", "git@github.com:org/.."],
            ["compare", "sample", "git@github.com:org/repo.git", "--personal-peer"],
            ["pull", "sample", "https://github.com/org/repo.git", "--approve", "x"],
        ):
            with self.subTest(command=args[0]), self.assertRaises(SystemExit):
                launch.dispatch(args)

    def test_no_sibling_import_and_correct_bootstrap_identity(self):
        import compare_skill as c
        import test_compare as pairs

        self.assertEqual(Path(c.s.__file__).resolve().parent, S)
        a = pairs.Compare()
        self.addCleanup(a.doCleanups)
        a.setUp()
        h = a.helper(a.A)
        self.assertEqual(h.name, "fetch-skill")
        (a.a / "new").touch()
        pairs.commit(a.a)
        report = a.call("sample", "--handoff", "--return-host", "origin")
        self.assertEqual(report["helper"]["status"], "BOOTSTRAP")
        msg = report["handoff"]
        fetch = next(line for line in msg.splitlines() if "git fetch " in line)
        self.assertTrue(fetch.endswith(fx.git(h, "rev-parse", "HEAD")))
        self.assertIn("-oForwardX11=no", fetch)
        self.assertIn("inspect fetch-skill ", msg)
        self.assertIn("inspect sample ", msg)
        self.assertNotIn("inspect pull-skill", msg)
        self.assertIn("fetch-skill", msg)
        (h / "scripts/layout.py").unlink()
        pairs.commit(h)
        incomplete = a.call("sample", "--handoff", "--return-host", "origin")
        self.assertEqual(incomplete["helper"]["status"], "REVIEW_HELPER")
        self.assertTrue(incomplete["handoff"].startswith("STOP"))
        for old in ("pull-skill", "compare-skill"):
            row = a.call(old)["rows"][old]
            self.assertEqual(row["relation"], "SUCCESSOR_AVAILABLE")
            self.assertEqual(row["local_successors"], ["fetch-skill"])
