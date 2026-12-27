"""Offline: independent synthetic homes. Never read a real profile or mailbox."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))


# No default: even an accidental fixture Git write outside setUp must fail
# before starting Git, not fall back to the invoking user's configuration.
_fixture_git = ContextVar("fixture_git")


def fixture(case, home, profile):
    import child_env
    import launch

    env = launch.fixture_env(home, profile)
    # Redirect only the skill's named lookups for in-process engine tests.
    # The OS, other modules and nested test runners retain their own settings.
    case.enterContext(patch.object(child_env, "getenv", env.get))
    # Keep fixture Git writes independent of the code under test.
    keys = ("HOME", "TMPDIR", "PATH", "GIT_CONFIG_NOSYSTEM", "GIT_CONFIG_GLOBAL")
    git_env = {key: env[key] for key in keys}
    case.addCleanup(_fixture_git.reset, _fixture_git.set(git_env))
    return env


@contextmanager
def tools(env):
    """Expose executable doubles on the fixture PATH only."""
    saved = env["PATH"]
    env["PATH"] = env["HOME"] + os.pathsep + saved
    try:
        yield
    finally:
        env["PATH"] = saved


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args], text=True, env=_fixture_git.get()
    ).strip()


def commit(p, message="fixture"):
    git(p, "add", "-A")
    git(p, "commit", "-qm", message)
    return git(p, "rev-parse", "HEAD")


class Transfer(unittest.TestCase):
    # This suite exercises the opt-in Git lifecycle; test_layout exercises defaults.
    independent = True

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="peer skills ")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.A, self.B, self.C = (self.base / x for x in "ABC")
        for h in (self.A, self.B, self.C):
            (h / "skills").mkdir(parents=True)
        self.env = fixture(self, self.base, self.B)
        git(self.base, "config", "--global", "user.name", "Fixture User")
        git(self.base, "config", "--global", "user.email", "fixture@example.invalid")

    def make(self, name="sample", home=None, git_repo=True, body="Hello", meta=""):
        p = (home or self.A) / "skills" / name
        p.mkdir(parents=True)
        (p / "SKILL.md").write_text(
            f"---\nname: {p.name}\ndescription: Use for offline checks.\n{meta}---\n{body}\n"
        )
        if git_repo:
            git(p, "init", "-q", "-b", "main")
            commit(p)
        return p

    def test_standalone_history(self):
        a = self.make()
        (a / "script").write_text("test")
        (a / "script").chmod(0o755)
        tip = commit(a)
        import engine as e

        b = self.B / "skills/sample"
        e.init(b)
        e.fetch(b, str(a), "HEAD", tip)
        self.assertEqual(e.integrate(b, tip), "INSTALL")
        self.assertEqual(git(b, "rev-parse", "HEAD"), tip)
        self.assertEqual(git(b, "status", "--short"), "")
        self.assertTrue(os.access(b / "script", os.X_OK))
        self.assertEqual(git(b, "remote"), "")
        self.assertFalse((b / ".git/objects/info/alternates").exists())

    def test_divergence(self):
        import engine as e

        a = self.make()
        b = self.B / "skills/sample"
        e.init(b)
        e.integrate(b, e.fetch(b, str(a), "HEAD"))
        (a / "a").write_text("shared")
        tip = commit(a)
        self.assertEqual(e.integrate(b, e.fetch(b, str(a), "HEAD")), "FAST_FORWARD")
        (b / "b").write_text("local")
        local = commit(b)
        self.assertEqual(e.integrate(b, tip), "LOCAL_AHEAD")
        (a / "a").write_text("new")
        tip = commit(a)
        self.assertEqual(e.integrate(b, e.fetch(b, str(a), "HEAD")), "MERGED")
        self.assertEqual(git(b, "show", "-s", "--format=%P"), local + " " + tip)
        self.assertEqual(
            git(b, "show", "-s", "--format=%an|%cn"),
            "Fixture User's Hermes|Fixture User's Hermes",
        )
        for p in (a, b):
            (p / "a").write_text(p.parent.parent.name)
            commit(p)
        with self.assertRaisesRegex(e.Stop, "conflict.*a"):
            e.integrate(b, e.fetch(b, str(a), "HEAD"))
        self.assertEqual(git(b, "status", "--short"), "")

    def test_snapshot_line(self):
        import engine as e

        a = self.make(git_repo=False)
        b = self.B / "skills/sample"
        e.init(b)

        def sync():
            return e.import_snapshot(
                b,
                e.inventory(a),
                "a" * 64,
                "no Git repository existed; transferred via local path",
            )

        self.assertEqual(sync()[0], "IMPORTED")
        first = e.oid(b)
        self.assertIn("no Git repository", git(b, "log", "-1", "--format=%B"))
        (b / "notes").write_text("local")
        commit(b)
        (a / "new").write_text("remote")
        kind, second = sync()
        self.assertEqual(kind, "MERGED")
        self.assertEqual(git(b, "rev-parse", second + "^"), first)
        self.assertEqual((b / "notes").read_text(), "local")
        self.assertEqual(sync(), ("LOCAL_AHEAD", second))
        (a / "new").unlink()
        sync()
        self.assertFalse((b / "new").exists())
        (a / "escape").symlink_to(self.base)
        with self.assertRaises(e.Stop):
            e.inventory(a)

    def test_single_roundtrip(self):
        a = self.make("category/sample")
        dest = self.B / "skills/category/sample"
        plan = self.plan("sample")
        self.assertFalse(dest.exists())
        self.assertEqual(plan["rows"]["sample"]["action"], "INSTALL")
        self.apply(plan, "sample")
        self.assertEqual(git(a, "rev-parse", "HEAD"), git(dest, "rev-parse", "HEAD"))
        (dest / "more").write_text("fix")
        commit(dest)
        self.sync("sample", source=self.B, target=self.A)
        self.assertEqual((a / "more").read_text(), "fix")
        self.assertEqual(self.plan("sample")["rows"]["sample"]["action"], "IDENTICAL")

    def call(self, *opts, source=None, target=None, error=False):
        args = [sys.executable, "-B", str(SCRIPTS / "pull_skill.py"), *opts]
        if (
            self.independent
            and "--layout" not in args
            and "--independent-receiver" not in args
        ):
            args += ["--layout", "independent"]
        if "--host" not in args:
            args += ["--source", str(source or self.A / "skills")]
        r = subprocess.run(
            args,
            capture_output=True,
            check=False,
            text=True,
            env=dict(self.env, HERMES_HOME=str(target or self.B)),
        )
        self.assertEqual(
            r.returncode == 0, not error, (r.stdout[-800:], r.stderr[-800:])
        )
        return json.loads(r.stdout)

    def plan(self, *opts, **kwargs):
        return self.call("inspect", *opts, **kwargs)

    def apply(self, plan, *opts, select="sample", **kw):
        return self.call(
            "pull", *opts, "--approve", plan["id"], "--select", select, **kw
        )

    def sync(self, *opts, select="sample", **kw):
        plan = self.plan(*opts, **kw)
        return self.apply(plan, *opts, select=select, **kw)

    def test_archive_and_subtree(self):
        repo = self.A / "skills"
        self.make("category/sample", git_repo=False)
        git(repo, "init", "-q", "-b", "main")
        commit(repo)
        self.sync("sample", "--subdir", "category/sample", source=repo.as_uri())
        dest = self.B / "skills/sample"
        self.assertTrue((dest / "SKILL.md").is_file())
        (repo / "category/sample/SKILL.md").open("a").close()
        (repo / "category/sample/feature").write_text("new feature")
        commit(repo)
        self.sync("sample", "--subdir", "category/sample", source=repo.as_uri())
        self.assertTrue((dest / "feature").exists())
        self.assertFalse((dest / "category").exists())
        self.assertIn(
            "error",
            self.plan("sample", source="http://example.invalid/a.git", error=True),
        )

    def test_posix_readonly_peer(self):
        # A transport double only; the POSIX commands and git-upload-pack are real.
        self.make("sample")
        self.make("plain", git_repo=False)
        sh = self.base / "ssh"
        sh.write_text('#!/bin/sh\nfor last do :; done\nexec sh -c "$last"\n')
        sh.chmod(0o700)
        with tools(self.env):
            for name in ("sample", "plain"):
                args = (name, "--host", "fixture", "--hermes-home", str(self.A))
                self.sync(*args, select=name)
                self.assertTrue((self.B / "skills" / name / "SKILL.md").exists())
                self.assertEqual(
                    (self.A / "skills" / name / ".git").exists(), name == "sample"
                )

    def test_preserve_and_dirty(self):
        a = self.make()
        self.sync("sample")
        b = self.B / "skills/sample"
        (b / "my-work").write_text("local change")
        (a / "new").write_text("peer change")
        commit(a)
        self.assertEqual(self.plan("sample")["rows"]["sample"]["action"], "BLOCKED")
        self.sync("sample", "--commit-local", "sample")
        self.assertEqual((b / "my-work").read_text(), "local change")
        self.assertEqual(git(b, "status", "--short"), "")
        (a / "rogue").write_text("stop")
        git(a, "add", "rogue")
        self.assertIn("uncommitted", self.plan("sample")["rows"]["sample"]["reason"])
        self.assertTrue(git(a, "status", "--short"))

    def test_origin_without_git(self):
        a = self.make(git_repo=False)
        self.sync("sample")
        b = self.B / "skills/sample"
        (b / "extension").write_text("improvement")
        commit(b)
        self.assertEqual(
            self.plan("sample", source=self.B, target=self.A)["rows"]["sample"][
                "action"
            ],
            "BLOCKED",
        )
        self.sync("sample", "--adopt", "sample", source=self.B, target=self.A)
        self.assertEqual(git(a, "rev-parse", "HEAD"), git(b, "rev-parse", "HEAD"))

    def test_incoming_history_and_links(self):
        a = self.make()
        bad = a / "access"
        bad.write_text("password" + " = " + repr("temporary-" + "test-data"))
        commit(a)
        bad.unlink()
        commit(a)
        r = self.plan("sample")
        self.assertNotIn("temporary-test-data", str(r))
        self.assertIn("sensitive", r["rows"]["sample"]["reason"])
        other = self.make("other")
        (other / "link").symlink_to(self.base)
        commit(other)
        self.assertEqual(self.plan("other")["rows"]["other"]["action"], "BLOCKED")

    def test_closure(self):
        self.make(
            meta="depends_on: [helper]\nmetadata:\n  hermes:\n    related_skills: [peer]\n"
        )
        helper = self.make("helper", meta="depends_on: [sample]\n")
        self.make("peer")
        self.make("consumer", self.B, meta="depends_on: [helper]\n")
        plan = self.plan("sample")
        self.assertEqual(set(plan["rows"]), {"sample", "helper", "peer"})
        self.assertEqual(plan["rows"]["helper"]["consumers"], ["consumer"])
        self.apply(plan, "sample", error=True)
        self.apply(plan, "sample", select="sample,helper")
        self.assertFalse((self.B / "skills/peer").exists())
        (helper / "fix").write_text("new")
        commit(helper)
        plan = self.plan("sample")
        self.assertTrue(plan["rows"]["helper"]["behind"])
        self.assertEqual(plan["rows"]["sample"]["action"], "IDENTICAL")
        self.apply(plan, "sample", error=True)
        self.apply(plan, "sample", "--accept-skips")
        self.assertFalse((self.B / "skills/helper/fix").exists())

    def test_bulk_judgment(self):
        self.make()
        self.make("other")
        self.make(
            "fragile", body="Read /Users/local-user/config and mail user@test.invalid"
        )
        plan = self.plan("--all")
        self.assertEqual(plan["advice"], "REVIEW_SELECTION")
        self.assertIn("fragile", plan["rows"])
        self.assertEqual(plan["rows"]["fragile"]["portability"], "ENVIRONMENT_BOUND")
        self.apply(plan, "--all", select="sample,fragile", error=True)
        self.assertEqual(list((self.B / "skills").glob("*/SKILL.md")), [])
        self.apply(plan, "--all", select="sample,other")
        self.assertFalse((self.B / "skills/fragile").exists())
        for n in ("one", "two"):
            self.make(n, body="different purpose")
            self.make(n, self.B, body="local safety policy")
        self.assertEqual(
            self.plan("--all")["advice"], "ADVISE_AGAINST_BLANKET_TRANSFER"
        )

    def test_replacement_not_shadow(self):
        current = self.make("original", self.B)
        new = self.make(
            "better", body="Replaces original; the prototype assumed one login."
        )
        (new / "references").mkdir()
        (new / "references/origin.json").write_text(
            json.dumps(
                {
                    "schema": 1,
                    "prototype": "original",
                    "replacement": "better",
                    "reason": "Fixed login assumptions",
                    "revision": "prototype-v1",
                }
            )
        )
        commit(new)
        plan = self.plan("original")
        self.assertEqual(plan["rows"]["original"]["action"], "SUCCESSOR_AVAILABLE")
        self.assertEqual(plan["rows"]["original"]["successors"], ["better"])
        self.apply(plan, "original", select="original", error=True)
        self.assertEqual(git(current, "rev-list", "--count", "HEAD"), "1")
        self.sync("better", select="better")
        self.assertTrue((self.B / "skills/better/references/origin.json").exists())

    def contract(self, p, mode, revision=1):
        (p / "references").mkdir(exist_ok=True)
        spec = {
            "schema_version": 1,
            "skill": p.name,
            "portability": mode,
            "contract_revision": revision,
            "bindings": [],
            "migrations": [
                {"id": "select-local-adapter", "description": "Bind here, never copy"}
            ],
        }
        (p / "references/portability.json").write_text(json.dumps(spec))
        (p / "references/portability.md").write_text(
            "Resolve profile-local identity before activating."
        )
        return commit(p)

    def test_local_branch(self):
        a = self.make()
        (a / "adapter").write_text("neutral\n")
        shared = self.contract(a, "adapted")
        patchfile = self.base / "local.diff"
        patchfile.write_text(
            "diff --git a/adapter b/adapter\n--- a/adapter\n+++ b/adapter\n@@ -1 +1 @@\n-neutral\n+private\n"
        )
        opts = ("sample", "--adapt", "sample=" + str(patchfile), "--confirm", "sample")
        self.sync(*opts)
        b = self.B / "skills/sample"
        self.assertEqual((b / "adapter").read_text(), "private\n")
        self.assertEqual(git(b, "rev-parse", "pull-skill/shared"), shared)
        (a / "fix").write_text("usable everywhere")
        commit(a)
        self.sync("sample", "--confirm", "sample")
        self.assertEqual((b / "adapter").read_text(), "private\n")
        self.assertTrue((b / "fix").exists())
        self.sync(
            "sample",
            "--confirm",
            "sample",
            "--adapt",
            "sample=native",
            source=self.B,
            target=self.C,
        )
        self.assertEqual((self.C / "skills/sample/adapter").read_text(), "neutral\n")
        self.assertEqual(self.plan("sample")["rows"]["sample"]["action"], "IDENTICAL")
        (b / "unclassified").write_text("unknown")
        commit(b)
        self.assertIn(
            "UNPROMOTED",
            self.plan("sample", source=self.B, target=self.A)["rows"]["sample"][
                "reason"
            ],
        )

    def test_generalized_reverse(self):
        a = self.make()
        self.sync("sample")
        b = self.B / "skills/sample"
        self.contract(b, "generalized")
        plan = self.plan("sample", source=self.B, target=self.A)
        self.assertEqual(plan["rows"]["sample"]["migrations"], ["select-local-adapter"])
        self.apply(plan, "sample", source=self.B, target=self.A, error=True)
        self.apply(plan, "sample", "--confirm", "sample", source=self.B, target=self.A)
        self.assertEqual(git(a, "rev-parse", "HEAD"), git(b, "rev-parse", "HEAD"))
        self.assertEqual(self.plan("sample")["rows"]["sample"]["migrations"], [])
        self.contract(a, "adapted", 1)
        self.assertIn(
            "contract conflict", self.plan("sample")["rows"]["sample"]["reason"]
        )

    def test_rollback_and_stale(self):
        a = self.make()
        other = self.make("other")
        self.sync("--all", select="sample,other")
        plan = self.plan("--all")
        for p in (a, other):
            (p / "fix").write_text("change")
            commit(p)
        self.apply(plan, "--all", select="sample,other", error=True)
        driver = self.base / "interrupt.py"
        driver.write_text("""import os, sys, runpy
from pathlib import Path
from unittest.mock import patch
script=sys.argv.pop(1)
original=Path.rename
def inject(self,to):
    if self.name=='sample' and Path(to).parent.name=='skills' and self.parent.name.startswith('plan-'):
        raise OSError('synthetic interruption')
    return original(self,to)
with patch.object(Path,'rename',inject):runpy.run_path(script,run_name='__main__')
""")
        plan = self.plan("--all")
        r = subprocess.run(
            [
                sys.executable,
                "-B",
                str(driver),
                str(SCRIPTS / "pull_skill.py"),
                "pull",
                "--all",
                "--source",
                str(self.A),
                "--approve",
                plan["id"],
                "--select",
                "sample,other",
            ],
            capture_output=True,
            check=False,
            text=True,
            env=self.env,
        )
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertIn("ROLLED_BACK", r.stdout, r.stderr)
        for n in ("sample", "other"):
            live = self.B / "skills" / n
            self.assertTrue((live / "SKILL.md").is_file())
            self.assertFalse((live / "fix").exists())
            self.assertEqual(git(live, "status", "--short"), "")

    def test_local_protection(self):
        a = self.make()
        self.sync("sample")
        b = self.B / "skills/sample"
        (b / ".git/info/exclude").write_text("private\n")
        (b / "private").write_text("do not overwrite")
        (a / "private").write_text("remote")
        commit(a)
        plan = self.plan("sample")
        self.assertIn("ignored", plan["rows"]["sample"]["reason"])
        self.assertEqual((b / "private").read_text(), "do not overwrite")
        (b / "private").unlink()
        (self.B / "skills/.usage.json").write_text(
            json.dumps({"sample": {"locked": True}})
        )
        self.assertIn("locked", self.plan("sample")["rows"]["sample"]["reason"])

    def test_review_and_boot(self):
        self.make()
        r = self.plan("sample", "--review")
        review = Path(r["review"]) / "sample"
        self.assertTrue((review / "SKILL.md").is_file())
        self.assertFalse((review / ".git").exists())
        self.assertFalse((self.B / "skills/sample").exists())
        import engine as e

        with self.assertRaises(e.Stop):
            e.validate({"A/a": (False, b""), "a/b": (False, b"")})

    def test_git_url_shared_ref_only(self):
        a = self.make()
        git(a, "branch", "pull-skill/shared")
        git(a, "checkout", "-qb", "pull-skill/local")
        (a / "private-adaptation").write_text("private")
        commit(a)
        self.sync("sample", source=a.as_uri())
        self.assertFalse((self.B / "skills/sample/private-adaptation").exists())

    def test_declaration_and_collisions(self):
        self.make("alias", self.B, body="old")
        p = self.B / "skills/alias/SKILL.md"
        p.write_text(p.read_text().replace("name: alias", "name: sample"))
        self.make()
        self.assertEqual(self.plan("sample")["rows"]["sample"]["action"], "BLOCKED")

    def test_plain_http_loopback(self):
        import functools
        import threading
        from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

        class Handler(SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass

        a = self.make()
        git(a, "update-server-info")
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0), functools.partial(Handler, directory=str(a / ".git"))
        )
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            self.sync(
                "sample",
                "--allow-http",
                source="http://127.0.0.1:" + str(server.server_port) + "/",
            )
            self.assertEqual(
                git(a, "rev-parse", "HEAD"),
                git(self.B / "skills/sample", "rev-parse", "HEAD"),
            )
        finally:
            server.shutdown()
            worker.join()
            server.server_close()

    def test_real_generalization_workspace(self):
        a = self.make(body="Read /Users/fixture/mail.")
        for p in (self.A, self.B, self.C):
            (p / "config.yaml").write_text(
                "skills:\n  config:\n    mail:\n      account: " + p.name + "\n"
            )
        plan = self.plan("sample", "--work-copy")
        c = Path(plan["review"]) / "sample"
        self.assertEqual(git(c, "rev-parse", "HEAD"), git(a, "rev-parse", "HEAD"))
        self.assertEqual(git(c, "remote"), "")
        f = c / "SKILL.md"
        f.write_text(
            f.read_text().replace(
                "/Users/fixture/mail", "the approved local mail adapter"
            )
        )
        self.contract(c, "generalized")
        meta = c / "references/portability.json"
        contract = json.loads(meta.read_text())
        contract["bindings"] = [
            {
                "id": "mail.account",
                "transfer": False,
                "source": "hermes_config",
                "key": "mail.account",
            }
        ]
        meta.write_text(json.dumps(contract))
        commit(c)
        self.sync("sample", "--confirm", "sample", source=c)
        self.sync("sample", "--confirm", "sample", source=self.B, target=self.A)
        (a / "improvement").write_text("shared")
        tip = commit(a)
        for target in (self.B, self.C):
            self.sync("sample", "--confirm", "sample", target=target)
            self.assertEqual(git(target / "skills/sample", "rev-parse", "HEAD"), tip)
        for p in (self.A, self.B, self.C):
            self.assertTrue(
                (p / "config.yaml").read_text().endswith("account: " + p.name + "\n")
            )

    def test_scoped_plain_source(self):
        a = self.make(git_repo=False)
        (a / ".env").write_text("private")
        r = self.plan("sample")
        self.assertEqual(r["rows"]["sample"]["action"], "BLOCKED")
        (a / ".env").unlink()
        (a / "ignored").write_text("not tracked")
        (a / ".gitignore").write_text("ignored\n")
        self.assertIn("ignored", self.plan("sample")["rows"]["sample"]["reason"])

    def test_dirty_peer_and_no_activation(self):
        a = self.make()
        self.sync("sample")
        b = self.B / "skills/sample"
        for p in (a, b):
            (p / "SKILL.md").write_text(
                (p / "SKILL.md").read_text() + p.parent.parent.name + "\n"
            )
            commit(p)
        was = git(b, "rev-parse", "HEAD")
        plan = self.plan("sample")
        self.assertIn("conflict", plan["rows"]["sample"]["reason"])
        self.apply(plan, "sample", error=True)
        self.assertEqual(git(b, "rev-parse", "HEAD"), was)
        self.assertEqual(git(b, "status", "--short"), "")
        self.assertFalse((b / ".git/MERGE_HEAD").exists())

    def test_effective_package_integrity(self):
        self.make()
        self.sync("sample")
        b = self.B / "skills/sample"
        # An untracked ignored helper on the receiving side can be executed despite Git status clean.
        (b / ".git/info/exclude").write_text("local.py\n")
        (b / "local.py").write_text("print(1)\n")
        plan = self.plan("sample")
        self.assertIn("ignored local", plan["rows"]["sample"]["reason"])

    def test_missing_scope_change(self):
        self.make(meta="depends_on: [absent]\n")
        plan = self.plan("sample")
        self.assertEqual(plan["rows"]["absent"]["action"], "UNAVAILABLE")
        # Approval for a root is not authority for more targets that materialize later.
        self.make("absent")
        self.apply(plan, "sample", select="sample,absent", error=True)
        self.assertFalse((self.B / "skills/sample").exists())

    def test_personal_peer_only(self):
        self.make()
        plan = self.plan("sample", "--personal-peer")
        self.assertEqual(plan["trust"], "personal")
        self.assertNotEqual(plan["id"], self.plan("sample")["id"])
        self.plan(
            "sample",
            "--personal-peer",
            source=(self.A / "skills/sample").as_uri(),
            error=True,
        )

    def test_can_transfer_itself(self):
        # Read only this skill's distributable files; never copy its live Git admin or profile.
        import shutil

        src = self.A / "skills" / "fetch-skill"
        src.mkdir()
        for name in ("SKILL.md", "scripts", "references"):
            item = SCRIPTS.parent / name
            if item.is_dir():
                shutil.copytree(
                    item,
                    src / name,
                    ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"),
                )
            else:
                shutil.copyfile(item, src / name)
        git(src, "init", "-q", "-b", "main")
        tip = commit(src)
        options = ("fetch-skill", "--personal-peer", "--confirm", "fetch-skill")
        r = self.plan(*options)
        row = r["rows"]["fetch-skill"]
        self.assertEqual(row["action"], "INSTALL", row.get("reason"))
        self.assertEqual(row["links"], {}, "bootstrap helper must stand alone")
        self.apply(r, *options, select="fetch-skill")
        self.assertEqual(git(self.B / "skills/fetch-skill", "rev-parse", "HEAD"), tip)
