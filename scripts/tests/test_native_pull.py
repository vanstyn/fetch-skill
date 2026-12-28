"""The public command must dispatch actual Hermes edits, never publish a directory."""

import json
import subprocess
import sys
import unittest

import test_transfer as fx


class NativePull(unittest.TestCase):
    def setUp(self):
        self.fx = fx.Transfer()
        self.fx.setUp()
        self.addCleanup(self.fx.doCleanups)
        self.source = self.fx.make(git_repo=False)
        self.target = self.fx.B / "skills/sample"

    def call(self, verb="pull", *flags, error=False, source=None):
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                str(fx.SCRIPTS / "pull_skill.py"),
                verb,
                "sample",
                "--source",
                str(source or self.source),
                *flags,
            ],
            cwd=self.fx.base,
            env=self.fx.env,
            check=False,
            capture_output=True,
            timeout=90,
            text=True,
        )
        self.assertEqual(
            p.returncode, 2 if error else 0, (p.stdout[-500:], p.stderr[-400:])
        )
        return json.loads(p.stdout)

    def test_native_ledger_and_unsupported_optional_changes(self):
        (self.source / "README.md").write_text("Published documentation")
        first = self.call()
        self.assertFalse((self.target / "README.md").exists())
        self.assertEqual(
            [w["path"] for w in first["rows"]["sample"]["warnings"]], ["README.md"]
        )
        ledger = self.fx.B / "skills/.curator_ledger.jsonl"
        self.assertEqual(
            json.loads(ledger.read_text().splitlines()[-1])["action"], "create"
        )
        self.assertEqual(first["status"], "PARTIAL")

    def test_executable_adapted_contract_cannot_be_projected_away(self):
        refs = self.source / "references"
        refs.mkdir()
        (refs / "portability.md").write_text("Local adapter required.")
        contract = refs / "portability.json"
        # Invalid source rules must be checked even if the mode can't transfer.
        contract.write_text("{}")
        contract.chmod(0o700)
        row = self.call("inspect")["rows"]["sample"]
        self.assertIn("unsupported portability contract", row.get("reason", ""))
        contract.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "skill": "sample",
                    "contract_revision": 1,
                    "portability": "adapted",
                }
            )
        )
        result = self.call()
        self.assertEqual(result["status"], "BLOCKED", result)
        self.assertFalse(self.target.exists())

    def test_incoming_manifest_must_survive_local_edits_and_deletions(self):
        (self.source / "references").mkdir()
        manifest = "references/supplements.json"
        (self.source / manifest).write_text('{"schema":1,"required":["assets/a"]}')
        (self.source / "assets").mkdir()
        (self.source / "assets/a").write_text("required")
        self.assertEqual(self.call()["status"], "COMMITTED")
        (self.source / "assets/b").write_text("new")
        local = self.target / manifest
        local.write_text('{"schema":1,"required":[]}')
        for deleted in (False, True):
            with self.subTest(deleted=deleted):
                if deleted:
                    local.unlink()
                result = self.call()
                self.assertEqual(result["status"], "BLOCKED", result)
                self.assertFalse((self.target / "assets/b").exists())

    def test_current_files_not_head(self):
        from test_transfer import commit, git

        git(self.source, "init", "-q", "-b", "main")
        commit(self.source)
        (self.source / "SKILL.md").write_text(
            (self.source / "SKILL.md").read_text() + "Working copy only.\n"
        )
        (self.source / "references").mkdir()
        (self.source / "references/note.md").write_text("untracked")
        r = self.call()
        self.assertEqual(r["status"], "COMMITTED", r)
        self.assertEqual(
            (self.source / "SKILL.md").read_bytes(),
            (self.target / "SKILL.md").read_bytes(),
        )
        self.assertFalse((self.target / ".git").exists())
        self.assertEqual((self.target / "references/note.md").read_text(), "untracked")
        self.assertTrue(git(self.source, "status", "--porcelain"))

    def test_compare_reads_working_files_even_without_git(self):
        from test_transfer import commit, git

        git(self.source, "init", "-q", "-b", "main")
        commit(self.source)
        (self.source / "SKILL.md").write_text(
            (self.source / "SKILL.md").read_text() + "Pending.\n"
        )
        (self.source / "README.md").write_text("Only on peer")
        dest = self.fx.make(home=self.fx.B, git_repo=False)
        p = subprocess.run(
            [
                sys.executable,
                "-B",
                str(fx.SCRIPTS / "compare_skill.py"),
                "sample",
                "--source",
                str(self.source),
                "--review",
            ],
            env=dict(self.fx.env, PATH=str(self.fx.base)),
            cwd=self.fx.base,
            check=False,
            capture_output=True,
            text=True,
            timeout=45,
        )
        self.assertEqual(p.returncode, 0, (p.stderr, p.stdout[:200]))
        row = json.loads(p.stdout)["rows"]["sample"]
        self.assertEqual(set(row["files"]), {"README.md", "SKILL.md"})
        self.assertIn("Pending.", fx.Path(row["review_file"]).read_text())
        self.assertNotIn("Pending.", (dest / "SKILL.md").read_text())

    def test_silent_noop_then_mixed_update_without_git(self):
        self.fx.env["PATH"] = str(self.fx.base)
        dest = self.fx.make(home=self.fx.B, git_repo=False)
        for root in (dest, self.source):
            (root / "README.md").write_text("Same README")
            (root / "assets").mkdir()
            (root / "assets/blob.bin").write_bytes(b"\x00\xff")
        ledger = self.fx.B / "skills/.curator_ledger.jsonl"
        stamps = {p: p.stat().st_mtime_ns for p in dest.rglob("*") if p.is_file()}
        same = self.call()
        self.assertEqual(same["status"], "UNCHANGED", same)
        self.assertNotIn("warnings", same["rows"]["sample"])
        self.assertFalse(ledger.exists())
        # A genuine guard refusal on an existing binary must not be bypassed.
        for root in (dest, self.source):
            (root / "assets/blob.bin").unlink()
        stamps.pop(dest / "assets/blob.bin")
        (self.source / "assets/new.txt").write_text("added")
        changed = self.call()
        self.assertEqual(changed["status"], "COMMITTED", changed)
        self.assertNotIn("warnings", changed["rows"]["sample"])
        self.assertEqual(changed["rows"]["sample"]["operations"], 1)
        self.assertEqual((dest / "assets/new.txt").read_text(), "added")
        self.assertEqual(
            [json.loads(l)["action"] for l in ledger.read_text().splitlines()],
            ["write_file"],
        )
        self.assertEqual({p: p.stat().st_mtime_ns for p in stamps}, stamps)
        (self.source / "README.md").write_text("Other")
        (self.source / "assets/new.txt").unlink()
        mixed = self.call()
        row = mixed["rows"]["sample"]
        self.assertEqual(mixed["status"], "PARTIAL", mixed)
        self.assertEqual(row["changes"], {"assets/new.txt": "removed"})
        self.assertEqual([w["path"] for w in row["warnings"]], ["README.md"])
        self.assertFalse((dest / "assets/new.txt").exists())
        self.assertEqual((dest / "README.md").read_text(), "Same README")
        previous = ledger.read_bytes()
        self.assertEqual(self.call()["status"], "PARTIAL")
        self.assertEqual(ledger.read_bytes(), previous)

    def test_batch_limit_counts_the_final_delta_not_local_edits(self):
        from tools.skill_manager_batch import _BATCH_MAX_OPS

        (self.source / "assets").mkdir()
        names = [f"assets/file{i}" for i in range(_BATCH_MAX_OPS - 1)]
        for path in names:
            (self.source / path).write_text("original")
        self.assertEqual(self.call()["status"], "COMMITTED")
        for path in names:
            (self.target / path).write_text("local")
        additions = {"assets/a": "added", "assets/b": "added"}
        for path in additions:
            (self.source / path).write_text("incoming")
        result = self.call()
        self.assertEqual(result["status"], "COMMITTED", result)
        self.assertEqual(result["rows"]["sample"]["changes"], additions)
        self.assertEqual(result["rows"]["sample"]["operations"], 2)
        self.assertTrue(
            all((self.target / path).read_text() == "local" for path in names)
        )

    def test_unseen_conflicts_need_specific_consent(self):
        dest = self.fx.make(home=self.fx.B, git_repo=False, body="Mine")
        plan = self.call()
        self.assertEqual(plan["status"], "DECISION_REQUIRED")
        flags = ("--approve", plan["id"], "--select", "sample", "--confirm", "sample")
        self.call("pull", *flags, error=True)
        self.assertIn("Mine", (dest / "SKILL.md").read_text())
        chosen = self.call("pull", *flags, "--take-source", "sample")
        self.assertEqual(chosen["status"], "COMMITTED", chosen)
        self.assertEqual(
            (dest / "SKILL.md").read_bytes(), (self.source / "SKILL.md").read_bytes()
        )

    def test_native_gate_stages_one_eligible_batch(self):
        (self.fx.B / "config.yaml").write_text("skills:\n  write_approval: true\n")
        (self.source / "README.md").write_text("Not eligible")
        (self.source / "templates").mkdir()
        (self.source / "templates/example.txt").write_text("${HERMES_SKILL_DIR}")
        report = self.call()
        self.assertEqual(report["status"], "PENDING", report)
        pending = self.fx.B / "pending/skills" / (report["pending_id"] + ".json")
        ops = json.loads(pending.read_text())["payload"]["operations"]
        self.assertEqual([op["action"] for op in ops], ["create", "write_file"])
        self.assertEqual(ops[-1]["file_content"], "${HERMES_SKILL_DIR}")
        self.assertFalse(self.target.exists())
        self.assertFalse(list((self.fx.B / "pull-skill/native-v1").glob("*.json")))

    def test_mixed_update_does_not_invent_a_deletion_baseline(self):
        dest = self.fx.make(home=self.fx.B, git_repo=False)
        for d in (dest, self.source):
            (d / "assets").mkdir()
            (d / "assets/local").write_text("local file")
        (self.source / "assets/new").write_text("shared")
        self.assertEqual(self.call()["status"], "COMMITTED")
        (self.source / "assets/local").unlink()
        self.assertEqual(self.call()["status"], "UNCHANGED")
        self.assertEqual((dest / "assets/local").read_text(), "local file")

    def test_explicit_shared_destination_requires_review(self):
        (self.fx.B / "config.yaml").write_text("skills:\n  create_dir: shared\n")
        plan = self.call()
        dest = self.fx.B / "shared/sample/SKILL.md"
        self.assertEqual(plan["status"], "DECISION_REQUIRED")
        self.assertFalse(dest.exists())
        result = self.call(
            "pull", "--approve", plan["id"], "--select", "sample", "--confirm", "sample"
        )
        self.assertEqual(result["status"], "COMMITTED", result)
        self.assertEqual(dest.read_bytes(), (self.source / "SKILL.md").read_bytes())

    def test_generic_confirmation_does_not_authorize_branch_switch(self):
        from test_transfer import commit, git

        git(self.source, "init", "-q", "-b", "main")
        commit(self.source)
        git(self.source, "checkout", "-qb", "other")
        (self.source / "SKILL.md").write_text(
            (self.source / "SKILL.md").read_text() + "Other\n"
        )
        commit(self.source)
        src = self.source.as_uri()
        first = self.call("pull", "--ref", "main", source=src)
        self.assertEqual(first["status"], "COMMITTED", first)
        second = self.call("pull", "--ref", "other", source=src)
        self.assertEqual(second["status"], "DECISION_REQUIRED", second)
        self.assertNotIn("Other", (self.target / "SKILL.md").read_text())

    def test_auto_discovered_url_move_cannot_authorize_a_deletion(self):
        repo = self.fx.A
        original = repo / "skills/tools/sample"
        original.parent.mkdir()
        self.source.rename(original)
        (original / "assets").mkdir()
        (original / "assets/a").write_text("keep")
        fx.git(repo, "init", "-q", "-b", "main")
        fx.commit(repo)
        first = self.call(source=repo.as_uri())
        self.assertEqual(first["status"], "COMMITTED", first)
        self.assertEqual(first["rows"]["sample"]["source_path"], "skills/tools/sample")
        target = self.fx.B / "skills/tools/sample/assets/a"
        self.assertEqual(target.read_text(), "keep")
        original.parent.rename(repo / "tools")
        (repo / "tools/sample/assets/a").unlink()
        fx.commit(repo)
        second = self.call(source=repo.as_uri())
        self.assertEqual(second["status"], "UNCHANGED", second)
        self.assertEqual(second["rows"]["sample"]["source_path"], "tools/sample")
        self.assertIsNone(second["rows"]["sample"]["base"])
        self.assertEqual(target.read_text(), "keep")

    def test_receiver_checkout_and_index_are_not_transfer_state(self):
        from test_transfer import git

        dest = self.fx.make(home=self.fx.B)
        md = dest / "SKILL.md"
        md.write_text(md.read_text() + "In index.\n")
        git(dest, "add", "SKILL.md")
        md.write_text(md.read_text() + "In working copy.\n")
        (self.source / "SKILL.md").write_bytes(md.read_bytes())
        (self.source / "references").mkdir()
        (self.source / "references/a.md").write_text("incoming")
        before = (
            git(dest, "write-tree"),
            git(dest, "rev-parse", "HEAD"),
            md.read_bytes(),
        )
        result = self.call()
        self.assertEqual(result["status"], "COMMITTED", result)
        self.assertEqual(
            before,
            (git(dest, "write-tree"), git(dest, "rev-parse", "HEAD"), md.read_bytes()),
        )
        self.assertEqual((dest / "references/a.md").read_text(), "incoming")

    def test_merged_instructions_still_need_an_omitted_runtime_file(self):
        self.assertEqual(self.call()["status"], "COMMITTED")
        (self.target / "SKILL.md").write_text(
            (self.target / "SKILL.md").read_text() + "Run helper.py.\n"
        )
        (self.source / "helper.py").write_text("pass")
        (self.source / "assets").mkdir()
        (self.source / "assets/other").write_text("test")
        result = self.call()
        self.assertEqual(result["status"], "BLOCKED")
        self.assertNotIn("helper.py", json.dumps(result))
        self.assertFalse((self.target / "assets/other").exists())

    def test_local_deletion_cannot_break_new_peer_instructions(self):
        (self.source / "scripts").mkdir()
        (self.source / "scripts/run.py").write_text("pass")
        self.assertEqual(self.call()["status"], "COMMITTED")
        (self.target / "scripts/run.py").unlink()
        md = self.source / "SKILL.md"
        original = md.read_text()
        md.write_text(original + "Run scripts/run.py.\n")
        result = self.call()
        self.assertEqual(result["status"], "BLOCKED", result)
        self.assertIn("required runtime file", result["reason"])
        self.assertEqual((self.target / "SKILL.md").read_text(), original)
        self.assertFalse((self.target / "scripts/run.py").exists())

    def test_first_install_cannot_invoke_a_missing_local_script(self):
        md = self.source / "SKILL.md"
        original = md.read_text()
        for body in (
            "Run scripts/run.py.",
            'Run `python3 -W "ignore" bin/tool`.',
            "bash -o pipefail bin/tool",
        ):
            with self.subTest(body=body):
                md.write_text(original + body + "\n")
                result = self.call()
                self.assertEqual(result["status"], "BLOCKED")
                self.assertIn("required runtime file", result["reason"])
                self.assertNotIn(body, json.dumps(result))
                self.assertFalse(self.target.exists())

    def test_example_beside_required_unsupported_tool_blocks_dry_run(self):
        md = self.source / "SKILL.md"
        md.write_text(
            md.read_text()
            + "Example: git status. You must then run `python3 bin/tool`.\n"
        )
        (self.source / "bin").mkdir()
        (self.source / "bin/tool").write_text("pass")
        row = self.call("pull", "--dry-run")["rows"]["sample"]
        self.assertEqual(row["action"], "BLOCKED", row)
        self.assertIn("required runtime file", row["reason"])
        self.assertFalse(self.target.exists())

    def test_interpreter_named_script_with_output_plans_normally(self):
        md = self.source / "SKILL.md"
        md.write_text(md.read_text() + "Run `python3 scripts/node ./result.txt`.\n")
        (self.source / "scripts").mkdir()
        (self.source / "scripts/node").write_text("pass")
        row = self.call("pull", "--dry-run")["rows"]["sample"]
        self.assertEqual(row["action"], "INSTALL", row)
        self.assertEqual(row["changes"], {"SKILL.md": "added", "scripts/node": "added"})
        self.assertFalse(self.target.exists())

    def test_only_baseline_knows_of_a_required_deleted_script(self):
        (self.source / "scripts").mkdir()
        (self.source / "scripts/run.py").write_text("pass")
        self.assertEqual(self.call()["status"], "COMMITTED")
        for directory in (self.target, self.source):
            (directory / "scripts/run.py").unlink()
        md = self.source / "SKILL.md"
        original = md.read_text()
        for body in ("Run scripts/run.py.", "The entry point is scripts/run.py."):
            with self.subTest(body=body):
                md.write_text(original + body + "\n")
                result = self.call()
                self.assertEqual(result["status"], "BLOCKED", result)
                self.assertIn("required runtime file", result["reason"])
                self.assertEqual((self.target / "SKILL.md").read_text(), original)

    def test_deleted_runtime_dependency_must_not_leave_broken_descriptor(self):
        (self.source / "scripts").mkdir()
        runtime = self.source / "scripts/run.py"
        runtime.write_text("pass")
        (self.source / "SKILL.md").write_text(
            (self.source / "SKILL.md").read_text() + "Use scripts/run.py.\n"
        )
        self.assertEqual(self.call()["status"], "COMMITTED")
        runtime.unlink()
        result = self.call()
        self.assertEqual(result["status"], "BLOCKED")
        self.assertEqual((self.target / "scripts/run.py").read_text(), "pass")

    def test_refuse_reusing_baseline_after_directory_replacement(self):
        (self.source / "references").mkdir()
        (self.source / "references/demo.md").write_text("test")
        self.assertEqual(self.call()["status"], "COMMITTED")
        self.target.rename(self.fx.base / "saved")
        self.fx.make(home=self.fx.B, git_repo=False)
        (self.target / "references").mkdir()
        (self.target / "references/demo.md").write_text("test")
        (self.source / "references/demo.md").unlink()
        self.assertEqual(self.call()["status"], "UNCHANGED")
        self.assertTrue((self.target / "references/demo.md").is_file())
