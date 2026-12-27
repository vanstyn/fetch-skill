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

    def invoke(self, *argv, error=False, race=None):
        # Exercise the same dispatch as launch.py after the installed interpreter
        # has bootstrapped; this interpreter already has the trusted runtime.
        import launch

        script, args = launch.dispatch(list(argv))
        entry = [str(S / script)] if race is None else [__file__, "--race", str(race)]
        p = subprocess.run(
            [sys.executable, "-B", *entry, *args],
            check=False,
            cwd=self.fx.base,
            env=self.fx.env,
            text=True,
            capture_output=True,
            timeout=60,
        )
        self.assertEqual(
            p.returncode, 2 if error else 0, (p.stdout[-400:], p.stderr[-400:])
        )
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
        plan = self.invoke("inspect", "sample", uri, *flags)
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

    def test_blank_selector_cannot_pull_from_working_directory(self):
        self.fx.make(home=self.fx.base, git_repo=False)
        for flag in ("--source", "--host"):
            for value in ("", " \t "):
                with self.subTest(flag=flag, value=value):
                    result = self.invoke("pull", "sample", flag, value, error=True)
                    self.assertIn("blank", result["error"])
                    self.assertFalse((self.fx.B / "skills/sample").exists())
        self.fx.make(home=self.fx.base / " peer ", git_repo=False)
        result = self.invoke("pull", "sample", "--source", " peer ")
        self.assertEqual(result["status"], "COMMITTED")

    def test_named_pull_installs_updates_then_reports_identical(self):
        repo = self.fx.make(git_repo=False)
        dest = self.fx.B / "skills/sample"
        args = ("sample", "--source", str(repo))
        for flags in (("--dry-run",), ("--review",), ("--work-copy",)):
            self.assertNotIn("status", self.invoke("pull", *args, *flags))
            self.assertFalse(dest.exists())
        first = self.invoke("pull", *args)
        self.assertEqual(first["status"], "COMMITTED")
        self.assertEqual(first["selected"], ["sample"])
        self.assertFalse((dest / ".git").exists())
        (repo / "new").write_text("update")
        plan = self.invoke("inspect", *args)
        self.assertFalse((dest / "new").exists())
        update = self.invoke("pull", *args, "--expect-plan", plan["id"])
        self.assertEqual(update["status"], "COMMITTED")
        self.assertEqual(update["rows"]["sample"]["action"], "UPDATE_FILES")
        self.assertEqual((dest / "new").read_text(), "update")
        (repo / "new").write_text("next")
        self.assertEqual(self.invoke("pull", *args)["status"], "COMMITTED")
        self.assertEqual((dest / "new").read_text(), "next")
        unchanged = self.invoke("pull", *args)
        self.assertEqual(unchanged["rows"]["sample"]["action"], "IDENTICAL")
        self.assertEqual(unchanged["status"], "UNCHANGED")
        (dest / "new").write_text("local")
        stopped = self.invoke("pull", *args)
        self.assertEqual(stopped["status"], "BLOCKED")
        self.assertEqual((dest / "new").read_text(), "local")

    def test_clean_history_pulls_but_conflict_does_not_publish(self):
        repo = self.fx.make()
        args = ("sample", repo.as_uri(), "--layout", "independent")
        dest = self.fx.B / "skills/sample"
        first = self.invoke("pull", *args)
        self.assertEqual(first["status"], "COMMITTED")
        (repo / "script").write_text("base")
        tip = fx.commit(repo)
        self.assertEqual(
            self.invoke("pull", *args)["rows"]["sample"]["action"], "FAST_FORWARD"
        )
        self.assertEqual(fx.git(dest, "rev-parse", "HEAD"), tip)
        (dest / "mine").write_text("mine")
        here = fx.commit(dest)
        self.assertEqual(self.invoke("pull", *args)["status"], "UNCHANGED")
        (repo / "theirs").write_text("theirs")
        peer = fx.commit(repo)
        merged = self.invoke("pull", *args)
        self.assertEqual(merged["status"], "COMMITTED")
        self.assertEqual(fx.git(dest, "show", "-s", "--format=%P"), here + " " + peer)
        for path in (repo, dest):
            (path / "script").write_text(str(path.parent.parent.name))
            fx.commit(path)
        old = fx.git(dest, "rev-parse", "HEAD")
        self.assertEqual(self.invoke("pull", *args)["status"], "BLOCKED")
        self.assertEqual(fx.git(dest, "rev-parse", "HEAD"), old)
        self.assertEqual(fx.git(dest, "status", "--porcelain"), "")

    def test_no_implicit_batch_selection_or_skips(self):
        self.fx.make(meta="depends_on: [helper]\n")
        self.fx.make("helper")
        dest = self.fx.B / "skills/sample"
        src = ("--source", str(self.fx.A / "skills"))
        for name, flags in (
            ("--all", ()),
            ("sample", ()),
            ("sample", ("--accept-skips",)),
        ):
            report = self.invoke("pull", name, *src, *flags)
            self.assertEqual(report["status"], "DECISION_REQUIRED")
            self.assertNotIn("transaction", report)
            self.assertFalse(dest.exists())
            self.assertFalse((dest.parent / "helper").exists())
        self.assertEqual(self.invoke("pull", "helper", *src)["status"], "COMMITTED")
        self.assertEqual(self.invoke("pull", "sample", *src)["selected"], ["sample"])

    def test_identical_dependency_still_needs_constraint_review(self):
        for home in (self.fx.A, self.fx.B):
            self.fx.make("leaf", home, git_repo=False, meta="version: '1.0'\n")
            self.fx.make(
                "helper",
                home,
                git_repo=False,
                meta="depends_on: [{name: leaf, version: '>=2.0'}]\n",
            )
        # The ordinary edge reaches leaf before helper's constrained edge.
        self.fx.make(git_repo=False, meta="depends_on: [leaf, helper]\n")
        src = ("--source", str(self.fx.A / "skills"))
        for name in ("helper", "sample"):
            with self.subTest(name=name):
                plan = self.invoke("pull", name, *src)
                self.assertEqual(plan["rows"]["leaf"]["action"], "IDENTICAL")
                self.assertEqual(plan["status"], "DECISION_REQUIRED")
                self.assertIn("constraint", plan["reason"])
                self.assertNotIn("transaction", plan)
                self.assertFalse((self.fx.B / "skills/sample").exists())
        result = self.invoke(
            "pull", "sample", *src, "--approve", plan["id"], "--select", "sample"
        )
        self.assertEqual(result["status"], "COMMITTED")
        self.assertEqual(result["skipped_requirements"], [])

    def test_routine_pull_rechecks_retained_dependencies_under_lock(self):
        self.fx.make(
            git_repo=False, meta="depends_on: [helper]\nrelated_skills: [advisory]\n"
        )
        for home in (self.fx.A, self.fx.B):
            self.fx.make("helper", home, git_repo=False, meta="depends_on: [leaf]\n")
            self.fx.make("group/leaf", home, git_repo=False)
            self.fx.make("advisory", home, git_repo=False)
        src, dst = self.fx.A / "skills", self.fx.B / "skills"
        args = ("pull", "sample", "--source", str(src))
        for changed, reason in (
            (dst / "helper/edit", "concurrent edit"),
            (dst / "group/leaf/edit", "concurrent edit"),
            (src / "group/leaf/edit", "snapshot changed"),
            (dst / "group/.git", "category belongs"),
            (dst / ".bundled_manifest", "ownership changed"),
        ):
            with self.subTest(changed=changed):
                result = self.invoke(*args, error=True, race=changed)
                self.assertIn(reason, result["error"])
                self.assertFalse((dst / "sample").exists())
                self.assertEqual(changed.read_text(), "leaf:fixture")
            changed.unlink(missing_ok=True)
        self.assertFalse(any(self.fx.B.glob("pull-skill/transactions/*/journal.json")))
        result = self.invoke(*args)
        self.assertEqual(result["status"], "COMMITTED")
        self.assertEqual(result["selected"], ["sample"])
        for name in ("helper", "leaf"):
            self.assertEqual(result["rows"][name]["action"], "IDENTICAL")
            self.assertNotIn("candidate", result["rows"][name])

    def test_pin_is_not_permission_to_skip_a_decision(self):
        repo = self.fx.make(meta="required_environment_variables: [DEMO_VALUE]\n")
        src = ("sample", "--source", str(repo))
        plan = self.invoke("inspect", *src)
        self.assertTrue(plan["rows"]["sample"]["review_required"])
        for flags in ((), ("--confirm", "sample")):
            result = self.invoke("pull", *src, "--expect-plan", plan["id"], *flags)
            self.assertEqual(result["status"], "DECISION_REQUIRED")
            self.assertNotIn("transaction", result)
            self.assertFalse((self.fx.B / "skills/sample").exists())
        approved = self.invoke(
            "pull",
            *src,
            "--approve",
            plan["id"],
            "--select",
            "sample",
            "--confirm",
            "sample",
        )
        self.assertEqual(approved["status"], "COMMITTED")

    def test_no_silent_fallback_to_routine_on_stale_or_partial_approval(self):
        repo = self.fx.make()
        plan = self.fx.plan("sample")
        (repo / "new").write_text("changed")
        fx.commit(repo)
        for flags in (
            ("--expect-plan", plan["id"]),
            ("--approve", plan["id"], "--select", "sample"),
            ("--select", "sample"),
            ("--approve", ""),
            ("--select", ""),
            ("--approve", "", "--select", "sample"),
        ):
            self.fx.call("pull", "sample", *flags, error=True)
            self.assertFalse((self.fx.B / "skills/sample").exists())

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

            self.assertEqual(
                self.invoke("pull", "sample", location)["status"], "COMMITTED"
            )
            self.assertTrue((self.fx.B / "skills/sample/SKILL.md").is_file())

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
        self.assertIn("--expect-plan", msg)
        self.assertNotIn("Show the plan and get explicit approval", msg)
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


# Inject only in the fixture's child process, after planning and acquiring locks.
if __name__ == "__main__" and sys.argv[1:2] == ["--race"]:
    import runpy
    from contextlib import contextmanager
    from unittest.mock import patch

    from hermes_constants import get_hermes_home
    from tools.skill_manager_tool import _skill_mutation_locks

    change = Path(sys.argv[2]).resolve()
    base = Path.cwd()
    if Path(get_hermes_home()) != base / "B" or not change.is_relative_to(base):
        raise AssertionError("expected isolated fixture paths")
    del sys.argv[1:3]

    @contextmanager
    def inject(names):
        with _skill_mutation_locks(names):
            if sorted(names) != ["helper", "leaf", "sample"]:
                raise AssertionError(f"wrong lock scope: {names}")
            with change.open("x") as file:
                file.write("leaf:fixture")
            yield

    with patch("tools.skill_manager_tool._skill_mutation_locks", inject):
        runpy.run_path(str(S / "pull_skill.py"), run_name="__main__")
