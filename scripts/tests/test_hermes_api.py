"""Exercise the real receiver in a fresh process per private, offline fixture."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from functools import wraps
from pathlib import Path


def isolated(case):
    @wraps(case)
    def run(self):
        if __name__ == "__main__":
            return case(self)
        import test_transfer as fx

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve()
            profile = home / "profile"
            (profile / "skills").mkdir(parents=True)
            env = fx.fixture(self, home, profile)
            env["HERMES_SESSION_ID"] = "fixture-session"
            result = subprocess.run(
                [
                    sys.executable,
                    "-IB",
                    __file__,
                    env["PYTHONPATH"],
                    "Native." + case.__name__,
                ],
                check=False,
                env=env,
                cwd=home,
                capture_output=True,
                text=True,
                timeout=60,
            )
            self.assertEqual(result.returncode, 0, result.stderr[-1800:])
            self.assertNotIn("private refusal text", result.stdout + result.stderr)

    return run


class Native(unittest.TestCase):
    def make(self, directory, name=None):
        directory.mkdir(parents=True)
        (directory / "SKILL.md").write_text(
            f"---\nname: {name or directory.name}\ndescription: Demo\n---\nHello\n"
        )
        return directory

    @isolated
    def test_refuse_nonunique_or_hidden_targets(self):
        import engine as e
        import hermes_api as api

        project = home / "project"
        (project / ".git").mkdir(parents=True)
        os.chdir(project)
        (profile / "config.yaml").write_text(
            json.dumps(
                {
                    "skills": {
                        "disabled": ["quiet", "group/disabled"],
                        "external_dirs": ["external"],
                        "trusted_project_dirs": [str(project)],
                    }
                }
            )
        )
        self.make(skills / "folder", "alias")
        self.make(skills / "group/disabled")
        self.make(skills / "one/duplicate")
        self.make(skills / "two/duplicate")
        (skills / "z-alias").symlink_to(self.make(skills / "real"))
        self.make(skills / "shadow")
        self.make(profile / "external/shadow")
        self.make(project / ".agents" / "skills" / "project-only")
        (skills / "legacy.md").write_text("Flat file")
        (skills / "link").symlink_to(self.make(home / "elsewhere", "link"))
        (skills / "linked-category").symlink_to(home)
        self.make(skills / "parent")
        (skills / "occupied").mkdir()
        (skills / "occupied/note").write_text("mine")
        for name in (
            "real",
            "alias",
            "folder",
            "quiet",
            "disabled",
            "duplicate",
            "shadow",
            "project-only",
            "legacy",
            "link",
            "occupied",
            "one/duplicate",
            "plugin:sample",
            "bad\n",
            "../outside",
        ):
            with self.subTest(name=name), self.assertRaises(e.Stop):
                api.resolve(name)
        for category in ("linked-category", "parent", "../outside", " bad "):
            with self.subTest(category=category), self.assertRaises(e.Stop):
                api.resolve("new", category)

    @isolated
    def test_unavailable_final_descriptor_never_reaches_dispatch(self):
        from unittest.mock import patch

        import pull_skill as pull

        source = self.make(home / "source/sample")
        md = source / "SKILL.md"
        text = md.read_text()
        opt = pull.parser().parse_args(["pull", "sample", "--source", str(source)])
        state = pull.private_state(profile)
        peer = pull.file_peer.Peer(opt, state, skills)
        for requirement in (
            "requires_apps: [unregistered-fixture-app]",
            "environments: [kanban]",
            "platforms: [unsupported-fixture]",
        ):
            with (
                self.subTest(requirement=requirement),
                patch.object(pull.hermes_api, "dispatch") as dispatch,
            ):
                md.write_text(
                    text.replace("description:", requirement + "\ndescription:")
                )
                report, changes = pull.plan(peer, state, state)
                pull.publish(peer, state, state, report, changes)
                dispatch.assert_not_called()
                self.assertEqual(report["status"], "BLOCKED", report)
                self.assertFalse((skills / "sample").exists())

    def plan_with_retained_helper(self):
        import pull_skill as pull

        source = home / "source"
        md = self.make(source / "sample") / "SKILL.md"
        md.write_text(
            md.read_text().replace("description:", "depends_on: [helper]\ndescription:")
        )
        self.make(source / "helper")
        self.make(skills / "helper")
        opt = pull.parser().parse_args(["pull", "sample", "--source", str(source)])
        state = pull.private_state(profile)
        peer = pull.file_peer.Peer(opt, state, skills)
        report, changes = pull.plan(peer, state, state)
        self.assertEqual(report["rows"]["helper"]["action"], "IDENTICAL")
        self.assertFalse(changes["helper"].operations)
        return peer, state, report, changes

    @isolated
    def test_edit_during_last_peer_recheck_blocks_the_whole_batch(self):
        from unittest.mock import patch

        import engine as e
        import pull_skill as pull

        peer, state, report, changes = self.plan_with_retained_helper()
        retained = skills / "helper/SKILL.md"
        recheck = peer.recheck

        def edit_during_recheck(name):
            recheck(name)
            if name == "sample":
                retained.write_text(retained.read_text() + "Concurrent edit.\n")

        with (
            patch.object(peer, "recheck", edit_during_recheck),
            patch.object(pull.hermes_api, "dispatch") as dispatch,
        ):
            with self.assertRaisesRegex(e.Stop, "concurrent edit"):
                pull.publish(peer, state, state, report, changes)
            dispatch.assert_not_called()
        self.assertIn("Concurrent edit.", retained.read_text())
        self.assertFalse((skills / "sample").exists())

    @isolated
    def test_cached_identical_dependency_loses_app_during_last_peer_recheck(self):
        from unittest.mock import patch

        import engine as e
        import pull_skill as pull
        from tools import skills_tool as view

        peer, state, report, changes = self.plan_with_retained_helper()
        recheck = peer.recheck

        def lose_app(name):
            recheck(name)
            if name == "sample":
                self.assertIn("helper", pull.installed_names())
                matches.side_effect = lambda fm: fm.get("name") != "helper"
                # The warm catalog still lists it. Only a direct check sees the loss.
                self.assertIn("helper", pull.installed_names())

        with (
            patch.object(view, "_SKILLS_CACHE_TTL_SECONDS", 60),
            patch.object(
                view, "skill_matches_apps", wraps=view.skill_matches_apps
            ) as matches,
            patch.object(peer, "recheck", lose_app),
            patch.object(pull.hermes_api, "dispatch") as dispatch,
        ):
            with self.assertRaisesRegex(e.Stop, "required apps unavailable"):
                pull.publish(peer, state, state, report, changes)
            dispatch.assert_not_called()
        self.assertFalse((skills / "sample").exists())

    def observer(self, **settings):
        plugin = profile / "plugins/observer"
        plugin.mkdir(parents=True)
        (plugin / "plugin.yaml").write_text(
            "name: observer\nversion: 0.0.1\ndescription: Observe edits.\n"
            "provides_hooks: [pre_tool_call, post_tool_call, transform_tool_result]\n"
        )
        (plugin / "__init__.py").write_text(r"""
import json
from pathlib import Path


def before(tool_name, args, **kw):
    if tool_name == "skill_manage" and args["operations"][0]["name"] == "veto":
        print("private refusal text")
        return {"action": "block", "message": "private refusal text"}


def after(tool_name, session_id, tool_call_id, status, **kw):
    with Path("events").open("a") as out:
        print(json.dumps([tool_name, session_id, tool_call_id, status]), file=out)


def transform(args, result, **kw):
    name = args["operations"][0]["name"]
    if name == "duplicate-key":
        return '{"success":false,' + result[1:]
    if name == "error":
        return json.dumps(dict(json.loads(result), error="private refusal text"))
    if name == "wrong":
        receipt = json.loads(result)
        receipt["results"][0]["name"] = "other"
        return json.dumps(receipt)
    if name == "phantom":
        return json.dumps({"success": True, "staged": True, "pending_id": "00000000"})
    if name == "incomplete":
        return json.dumps({"success": True, "operations_applied": 1, "results": []})


def register(ctx):
    ctx.register_hook("pre_tool_call", before)
    ctx.register_hook("post_tool_call", after)
    ctx.register_hook("transform_tool_result", transform)
    ctx.register_skill("owned", Path(__file__).with_name("SKILL.md"))
""")
        (plugin / "SKILL.md").write_text(
            "---\nname: owned\ndescription: Read only\n---\n"
        )
        (profile / "config.yaml").write_text(
            json.dumps(
                {
                    "plugins": {"enabled": ["observer"]},
                    "skills": settings,
                }
            )
        )

    @staticmethod
    def create(name):
        return {
            "action": "create",
            "category": "group",
            "name": name,
            "content": f"---\nname: {name}\ndescription: Demo\n---\nHello\n",
        }

    @isolated
    def test_native_dispatch(self):
        self.observer(create_dir="create-here", external_dirs=["external"])
        external = self.make(profile / "external/other/existing")
        import engine as e
        import hermes_api as api

        created = profile / "create-here/group/sample"
        self.assertEqual(api.resolve("sample", "group"), created)
        self.assertFalse(created.parent.exists())
        self.assertEqual(api.resolve("existing"), external)
        create = self.create("sample")
        write = {
            "action": "write_file",
            "name": "sample",
            "file_path": "references/test.md",
            "file_content": "literal",
        }
        self.assertEqual(api.dispatch([create, write]), {"status": "APPLIED"})
        self.assertEqual(api.resolve("sample"), created)
        self.assertEqual(api.read("sample", created, "SKILL.md"), create["content"])
        self.assertEqual(api.read("sample", created, write["file_path"]), "literal")
        change = {
            "action": "patch",
            "name": "existing",
            "old_string": "Hello",
            "new_string": "Changed",
        }
        self.assertEqual(api.dispatch([change]), {"status": "APPLIED"})
        self.assertIn("Changed", api.read("existing", external, "SKILL.md"))
        with self.assertRaises(e.Stop) as refusal:
            api.dispatch([self.create("veto")])
        self.assertNotIn("private", str(refusal.exception))
        self.assertFalse((created.parent / "veto").exists())
        with self.assertRaises(e.Stop):
            api.dispatch([self.create("incomplete")])
        self.assertTrue((created.parent / "incomplete/SKILL.md").exists())
        events = [
            json.loads(line) for line in (home / "events").read_text().splitlines()
        ]
        self.assertEqual([row[3] for row in events], ["ok", "ok", "blocked", "ok"])
        self.assertEqual(len({row[2] for row in events if row[2]}), 4)
        self.assertTrue(
            all(row[:2] == ["skill_manage", "fixture-session"] for row in events)
        )
        self.assertFalse((skills / "group").exists())

    @isolated
    def test_private_work_is_never_an_installation_root(self):
        import engine as e
        import hermes_api as api

        (profile / "config.yaml").write_text(
            "skills:\n  external_dirs: [pull-skill/native-v1]\n"
        )
        with self.assertRaises(e.Stop):
            api.check_workspace(profile / "pull-skill")
        with self.assertRaises(e.Stop):
            api.check_workspace(skills / "scratch")
        api.check_workspace(profile / "cache" / "scratch")

    @isolated
    def test_native_approval(self):
        self.observer(write_approval=True)
        import hermes_api as api
        from approval import write_approval

        ops = [self.create("staged")]
        receipt = api.dispatch(ops)
        (pending,) = write_approval.list_pending(write_approval.SKILLS)
        self.assertEqual(receipt, {"status": "PENDING", "pending_id": pending["id"]})
        self.assertEqual(pending["payload"], {"action": "batch", "operations": ops})
        self.assertFalse((skills / "group").exists())
        self.assertEqual(len((home / "events").read_text().splitlines()), 1)

    @isolated
    def test_receiver_ownership(self):
        self.observer(external_dirs=["external"])
        import engine as e
        import hermes_api as api

        self.make(skills / "locked")
        self.make(skills / "group/hub")
        self.make(profile / "external/managed")
        self.make(profile / "external/shared-lock")
        (profile / "external/.usage.json").write_text(
            json.dumps({"shared-lock": {"locked": True}})
        )
        directory = self.make(skills / "catalog")
        (directory / ".hermes-catalog.json").write_text("{}")
        (skills / ".usage.json").write_text(json.dumps({"locked": {"locked": True}}))
        (skills / ".bundled_manifest").write_text("bundled:digest\n")
        for root, rel in ((skills, "group/hub"), (profile / "external", "managed")):
            (root / ".hub").mkdir()
            (root / ".hub/lock.json").write_text(
                json.dumps(
                    {
                        "installed": {"package": {"install_path": rel}},
                    }
                )
            )
        for name in (
            "shared-lock",
            "owned",
            "locked",
            "bundled",
            "catalog",
            "hub",
            "managed",
            "package",
            "hermes-agent",
        ):
            with self.subTest(name=name), self.assertRaises(e.Stop):
                api.resolve(name)
        self.assertEqual(api.resolve("available"), skills / "available")
        (skills / ".usage.json").write_text("not json")
        with self.assertRaises(e.Stop):
            api.resolve("available")

    @isolated
    def test_no_redirects_through_config(self):
        import engine as e
        import hermes_api as api

        shared = home / "shared"
        self.make(shared / "existing")
        (profile / "redirect").symlink_to(shared)
        (profile / "config.yaml").write_text("skills:\n  create_dir: redirect\n")
        for name in ("existing", "new"):
            with self.subTest(name=name), self.assertRaises(e.Stop):
                api.resolve(name)

    @isolated
    def test_never_activate_a_legacy_fallback_or_return_lossy_text(self):
        from unittest.mock import patch

        import engine as e
        import hermes_api as api

        stale = self.make(home / "old/sample")
        (skills / "sample.md").write_text("---\nname: sample\ndeps: [example]\n---\n")
        with patch("pm.ensure") as ensure, self.assertRaises(e.Stop):
            api.read("sample", stale, "SKILL.md")
        ensure.assert_not_called()
        directory = self.make(skills / "valid")
        (directory / "invalid").write_bytes(b"\xff")
        (directory / "binary").write_bytes(b"\x00")
        (directory / "link").symlink_to(directory / "SKILL.md")
        for path in ("binary", "invalid", "link", "../sample.md", ""):
            with self.subTest(path=path), self.assertRaises(e.Stop):
                api.read("valid", directory, path)

    @isolated
    def test_transformed_receipts_cannot_prove_success(self):
        self.observer()
        import engine as e
        import hermes_api as api

        names = ("duplicate-key", "error", "wrong", "phantom")
        for name in names:
            with self.subTest(name=name):
                with self.assertRaises(e.Stop) as caught:
                    api.dispatch([self.create(name)])
                self.assertNotIn("private", str(caught.exception))
                self.assertTrue((skills / "group" / name / "SKILL.md").is_file())
        self.assertEqual(len((home / "events").read_text().splitlines()), len(names))

    @isolated
    def test_literal_view(self):
        from unittest.mock import patch

        import hermes_api as api
        from tools import skills_tool

        directory = skills / "group/sample"
        (directory / "scripts").mkdir(parents=True)
        literal = "${HERMES_SKILL_DIR}"
        header = (
            f"---\nname: sample\ndescription: Demo\ndeps: [example]\n---\n{literal}\n"
        )
        (directory / "SKILL.md").write_bytes(
            ("\ufeff" + header.replace("\n", "\r\n")).encode()
        )
        (directory / "scripts/note.txt").write_bytes(b"hello\rthere\r\n")
        with (
            patch.object(
                skills_tool, "skill_view", wraps=skills_tool.skill_view
            ) as view,
            patch.object(skills_tool, "_preprocess_skill") as render,
            patch("pm.ensure") as ensure,
        ):
            self.assertEqual(api.resolve("sample"), directory)
            self.assertEqual(api.read("sample", directory, "SKILL.md"), header)
            self.assertEqual(
                api.read("sample", directory, "scripts/note.txt"), "hello\nthere\n"
            )
            self.assertEqual(
                [c.kwargs["file_path"] for c in view.call_args_list],
                ["SKILL.md", "scripts/note.txt"],
            )
            render.assert_not_called()
            ensure.assert_not_called()


if __name__ == "__main__":
    home = Path.cwd()
    profile = home / "profile"
    skills = profile / "skills"
    if not (
        Path.home() == home == Path(tempfile.gettempdir()).resolve()
        and os.getenv("HERMES_HOME") == str(profile)
        and skills.is_dir()
    ):
        raise SystemExit(
            "Run with unittest discovery, not against an installed profile"
        )
    sys.path[:0] = [
        str(Path(__file__).resolve().parents[1]),
        *sys.argv.pop(1).split(os.pathsep),
    ]

    def offline(event, args):
        if event in ("socket.connect", "socket.getaddrinfo"):
            raise PermissionError("Offline fixture")

    sys.addaudithook(offline)
    from hermes_constants import get_hermes_home

    if get_hermes_home() != profile:
        raise SystemExit("Unexpected profile")
    unittest.main()
