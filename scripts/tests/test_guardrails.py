"""Security regressions using only disposable local fixtures."""

import json
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import test_transfer as fixtures  # Adds the trusted scripts directory to sys.path.

# isort: split
import engine as e
import policy
import sources

SELECTOR = {
    "id": "selector",
    "source": "hermes_config",
    "key": "mail.account",
    "transfer": False,
}


class Guardrails(unittest.TestCase):
    def setUp(self):
        self.fx = fixtures.Transfer()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()

    def test_inherited_hooks_path_stops_checkout(self):
        src = self.fx.make()
        stage = self.fx.base / "stage"
        e.init(stage)
        tip = e.fetch(stage, str(src), "HEAD")
        # Plain configuration only: no hook or executable in the fixture.
        include = self.fx.base / "included.conf"
        include.write_text("[core]\n\thooksPath = .githooks\n")
        fixtures.git(stage, "config", "--global", "include.path", str(include))
        with self.assertRaisesRegex(e.Stop, "hooksPath"):
            e.integrate(stage, tip)
        self.assertFalse((stage / "SKILL.md").exists())
        with self.assertRaisesRegex(e.Stop, "hooksPath"):
            sources.probe(src)

    def test_local_hooks_path_stops_commit_without_overriding_it(self):
        stage = self.fx.make()
        before = e.oid(stage)
        (stage / "local").write_text("fixture")
        fixtures.git(stage, "add", "local")
        path = str(self.fx.base / "hooks")
        fixtures.git(stage, "config", "--local", "core.hooksPath", path)
        with self.assertRaisesRegex(e.Stop, "hooksPath"):
            e.save(stage, "fixture")
        self.assertEqual(e.oid(stage), before)
        self.assertEqual(fixtures.git(stage, "config", "core.hooksPath"), path)

    def test_approval_pins_only_required_local_settings(self):
        src = self.fx.make()
        self.fx.contract(src, "generalized")
        spec = src / policy.CONTRACT
        rule = json.loads(spec.read_text())
        rule["bindings"] = [
            SELECTOR,
            {**SELECTOR, "id": "hint", "key": "mail.hint", "required": False},
            {"id": "adapter", "source": "local_adapter", "transfer": False},
        ]
        spec.write_text(json.dumps(rule))
        fixtures.commit(src)
        config = self.fx.B / "config.yaml"

        def inspect(account, hint):
            contents = f"skills:\n  config:\n    mail:\n      account: {account}\n      hint: {hint}\n"
            config.write_text(contents)
            report = self.fx.plan("sample")
            self.assertEqual(report["rows"]["sample"]["action"], "INSTALL")
            self.assertNotIn(account, json.dumps(report))
            self.assertNotIn(hint, json.dumps(report))
            self.assertEqual(config.read_text(), contents)
            return report

        approved = inspect("alpha-alias", "hint-one")
        self.assertEqual(approved["id"], inspect("alpha-alias", "hint-two")["id"])
        self.assertNotEqual(approved["id"], inspect("bravo-alias", "hint-two")["id"])
        failure = self.fx.apply(approved, "sample", "--confirm", "sample", error=True)
        self.assertIn("plan changed", failure["error"])
        self.assertFalse((self.fx.B / "skills/sample").exists())

    def test_guard_rechecks_binding_after_planning(self):
        root = self.fx.B / "skills"
        row = {"path": "sample"}
        mail = {"account": "alpha-alias"}
        config = SimpleNamespace(
            load_config_readonly=dict,
            read_raw_config=lambda: {"skills": {"config": {"mail": mail}}},
        )
        utils = SimpleNamespace(
            get_all_skills_dirs=list,
            get_project_skills_dirs=list,
            get_disabled_skill_names=list,
            iter_skill_index_files=None,
        )
        with patch.dict(
            sys.modules,
            {
                "agent.skill_utils": utils,
                "tools.skill_usage": SimpleNamespace(
                    locked_skill_names=lambda strict: []
                ),
                "hermes_cli.config": config,
            },
        ):
            policy.migration(
                {},
                {
                    "contract_revision": 1,
                    "portability": "generalized",
                    "bindings": [SELECTOR],
                },
                row,
            )
            policy.receiver_guard("sample", root / "sample", root, row)
            mail["account"] = "bravo-alias"
            with self.assertRaisesRegex(e.Stop, "changed"):
                policy.receiver_guard("sample", root / "sample", root, row)
            mail.clear()
            with self.assertRaisesRegex(e.Stop, "required"):
                policy.receiver_guard("sample", root / "sample", root, row)

    def test_direct_ssh_skill_never_requests_sibling_notices(self):
        src = self.fx.make(git_repo=False)
        sibling = self.fx.make("other", git_repo=False)
        (sibling / "references").mkdir()
        (sibling / "references/origin.json").write_text(
            json.dumps({"schema": 1, "prototype": "original", "replacement": "other"})
        )
        ssh = self.fx.base / "ssh"
        ssh.write_text(
            "#!/bin/sh\nfor last do :; done\n"
            'printf "call\\n" >> "$HOME/calls"\n'
            'exec /bin/sh -c "$last"\n'
        )
        ssh.chmod(0o700)

        def peer(path):
            opt = SimpleNamespace(
                source=f"fixture:{path}", host=None, user=None, port=None
            )
            return sources.Peer(opt, self.fx.base, self.fx.B / "skills")

        with fixtures.tools(self.fx.env):
            single = peer(src)
            self.assertEqual(single.ssh[-1], "fixture")
            self.assertEqual(single.items, {"sample": "sample"})
            self.assertEqual(sources.successors(single), {})
            self.assertEqual(
                (self.fx.base / "calls").read_text(),
                "call\n",
                "requested notices outside the skill",
            )
            self.assertTrue(single.single)
            # A library containing just one skill must still discover its notices.
            src.rename(self.fx.base / "moved")
            library = peer(sibling.parent)
            self.assertFalse(library.single)
            self.assertEqual(sources.successors(library), {}, "missing scope is narrow")
            library.opt.all = True
            self.assertEqual(sources.successors(library), {"original": ["other"]})

    def test_credential_whitespace_stays_on_one_line(self):
        scan = policy.CREDENTIAL_PATTERN.search
        blank_lines = b" \t\r\n" * 4096
        value = b"plain-fixture-text"
        assignment = b' \t"mail_api_key"\t:  "' + value + b'"'
        self.assertEqual(scan(blank_lines + assignment).start(), len(blank_lines))
        self.assertIsNone(scan(blank_lines))
        self.assertIsNotNone(scan(b"Authorization:\tBearer " + value))
        self.assertIsNotNone(scan(b"  password = " + value))
        for prefix in (
            b"password\n = ",
            b"token: \r\n",
            b"authorization:\nbearer ",
            b"authorization: bearer\n",
        ):
            with self.subTest(prefix=prefix):
                self.assertIsNone(scan(prefix + value))

    def test_exported_credentials_and_deleted_envrc(self):
        prefix = b"export SERVICE_" + b"TOKEN" + b'="'
        policy.inspect_files({"setup.sh": (False, prefix + b'${LOCAL_VALUE}"')})
        with self.subTest(scan="export"), self.assertRaises(policy.Sensitive):
            policy.inspect_files({"setup.sh": (False, prefix + b'fixture-value"')})
        src = self.fx.make()
        rc = src / ".envrc"
        rc.write_text("fixture")
        fixtures.commit(src)
        rc.unlink()
        with self.assertRaisesRegex(policy.Sensitive, "historical path"):
            policy.history(src, fixtures.commit(src))

    def test_history_checks_every_name_even_when_git_reuses_objects(self):
        for case in ("rename", "duplicate", "moved-tree"):
            with self.subTest(case=case):
                src = self.fx.make(case)
                safe = src / "notes.txt"
                rc = src / ".envrc"
                if case == "rename":
                    rc.write_text("fixture")
                    fixtures.commit(src)
                    rc.rename(safe)
                elif case == "duplicate":
                    safe.write_text("fixture")
                    # Ensure Git lists the harmless name first in the same tree walk.
                    rc = src / "tools/.envrc"
                    rc.parent.mkdir()
                    rc.write_bytes(safe.read_bytes())
                else:
                    # The same subtree first under a sensitive name, later nested.
                    rc.mkdir()
                    (rc / "notes.txt").write_text("fixture")
                    fixtures.commit(src)
                    (src / "nested").mkdir()
                    rc.rename(src / "nested/moved")
                tip = fixtures.commit(src)
                with self.assertRaisesRegex(
                    policy.Sensitive, "^sensitive historical path$"
                ):
                    policy.history(src, tip)

    def test_quoted_json_continuations_in_files_and_deleted_history(self):
        key = json.dumps("pass" + "word")
        value = json.dumps("temporary-" + "fixture-text")
        for i, separator in enumerate((":\n", ": \r\n  \t", "\n  :\n    ")):
            raw = ("{\n  " + key + separator + value + "\n}\n").encode()
            self.assertEqual(json.loads(raw)[json.loads(key)], json.loads(value))
            with (
                self.subTest(separator=separator, scan="file"),
                self.assertRaisesRegex(e.Stop, "sensitive file"),
            ):
                policy.inspect_files({"settings.json": (False, raw)})
            with self.subTest(separator=separator, scan="history"):
                src = self.fx.make(f"history-{i}")
                settings = src / "settings.json"
                settings.write_bytes(raw)
                fixtures.commit(src)
                settings.unlink()
                tip = fixtures.commit(src)
                self.assertNotIn(settings.name, e.tree_files(src, tip))
                with self.assertRaisesRegex(e.Stop, "sensitive historical content"):
                    policy.history(src, tip)

    def test_markdown_source_examples_exclude_only_the_argument_path(self):
        # Assemble the instructions so this test isn't itself a dependency declaration.
        load = "Load "
        view = "skill_view"
        root = "/srv/" + "skills/"
        body = (
            f"{load}`helper` before running import --source PATH\n"
            f"--source 'peer:{root}example' then {view}(name='after')\n"
            f"--subdir {root}group/demo/ and read {root}group/real/README\n"
            f"--source\n{load}`following`\n"
        )
        src = self.fx.make(git_repo=False, body=body)
        guide = (
            f'--source="/With Spaces{root}example" and {load}`guide`\n'
            f"--subdir\n{root}next/README\n"
        )
        files = e.inventory(src)
        files["guide.md"] = (False, guide.encode())
        self.assertEqual(
            policy.links(files),
            {
                "helper": "inferred:SKILL.md",
                "after": "inferred:SKILL.md",
                "real": "inferred:SKILL.md",
                "following": "inferred:SKILL.md",
                "guide": "inferred:guide.md",
                "next": "inferred:guide.md",
            },
        )

    def test_git_notice_size_and_category_checked_before_read(self):
        repo = self.fx.A
        src = self.fx.make("category/sample", git_repo=False)
        refs = src / "references"
        notices = refs / "supersedes"
        notices.mkdir(parents=True)

        def notice(old):
            return json.dumps(
                {"schema": 1, "prototype": old, "replacement": "sample"}
            ).encode()

        oversized = notice("too-large").ljust(16384)
        (refs / "origin.json").write_bytes(oversized)
        (notices / "original.json").write_bytes(notice("original").ljust(16383))
        (notices / "different.json").write_bytes(notice("wrong-name"))
        (notices / "_invalid.json").write_bytes(notice("invalid"))
        outside = repo / "skills/other/sample/references"
        outside.mkdir(parents=True)
        (outside / "origin.json").write_bytes(notice("outside"))
        fixtures.git(repo, "init", "-q", "-b", "main")
        fixtures.commit(repo)
        git = e.git

        def checked_git(*args, **kwargs):
            result = git(*args, **kwargs)
            self.assertFalse(
                oversized in result.stdout, "materialized an oversized notice"
            )
            self.assertFalse(
                notice("outside") in result.stdout, "read outside the category"
            )
            self.assertFalse(
                notice("invalid") in result.stdout, "read invalid notice path"
            )
            return result

        for sub in (None, "skills/category/sample"):
            with (
                self.subTest(subdir=sub),
                patch.object(e, "git", side_effect=checked_git),
            ):
                opt = SimpleNamespace(
                    source=repo.as_uri(), host=None, subdir=sub, ref="HEAD"
                )
                work = self.fx.base / ("subtree" if sub else "library")
                peer = sources.Peer(opt, work, self.fx.B / "skills")
                self.assertEqual(sources.successors(peer), {"original": ["sample"]})
