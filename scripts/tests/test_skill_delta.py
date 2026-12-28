"""Offline native operation planning: no dispatch or skill discovery."""

import unittest
from unittest.mock import patch

import test_transfer  # noqa: F401 - add the trusted scripts directory to sys.path

HEADER = b"---\nname: sample\ndescription: Use for offline checks.\n---\n"
ROOT = {"SKILL.md": (False, HEADER + b"Instructions.\n")}


class SkillDelta(unittest.TestCase):
    def test_required_supplements_cannot_stay_stale(self):
        import engine
        import skill_delta

        before = ROOT | {
            "references/supplements.json": (
                False,
                b'{"schema":1,"required":["data/table"]}',
            ),
            "data/table": (False, b"old"),
        }
        desired = before | {"data/table": (False, b"new")}
        with self.assertRaisesRegex(engine.Stop, "required"):
            skill_delta.build("sample", None, before, desired)

    def test_unrepresentable_control_files_are_not_optional(self):
        import engine
        import skill_delta

        for path in (
            "references/portability.json",
            "references/portability.md",
            "references/supplements.json",
            "references/origin.json",
            "references/supersedes/old.json",
        ):
            control = (True, b'{"schema":1,"required":[]}')
            with (
                self.subTest(path=path),
                self.assertRaisesRegex(engine.Stop, "required"),
            ):
                skill_delta.build("sample", None, {}, ROOT | {path: control})

    def test_control_alias_cannot_bypass_the_canonical_contract(self):
        import engine
        import skill_delta

        desired = ROOT | {"references/Portability.json": (False, b"{}")}
        with self.assertRaisesRegex(engine.Stop, "control"):
            skill_delta.build("sample", None, {}, desired)

    def test_unreadable_requirements_are_not_optional(self):
        import engine
        import skill_delta

        desired = ROOT | {
            "references/supplements.json": (False, b"not valid requirements"),
            "unsupported": (False, b"optional?"),
        }
        with self.assertRaises(engine.Stop) as stop:
            skill_delta.build("sample", None, {}, desired)
        self.assertNotIn("not valid", str(stop.exception))

    def test_explicit_runtime_use_without_a_script_extension(self):
        import engine
        import skill_delta

        for body in (
            b"Run `bin/tool`.",
            b"Use bash bin/tool",
            b"required: bin/tool",
            b"Run `python3 -I bin/tool`.",
            b'Run `python3 -I -B "bin/tool"`.',
            b"Run `python3 -X dev -I bin/tool`.",
            b"Run `python3 -I -W ignore bin/tool`.",
            b"Use `bash -eu -- bin/tool`.",
        ):
            desired = {"SKILL.md": (False, HEADER + body), "bin/tool": (False, b"run")}
            with self.subTest(body=body), self.assertRaises(engine.Stop):
                skill_delta.build("sample", None, {}, desired)

    def test_interpreter_option_values_before_unsupported_script(self):
        import engine
        import skill_delta

        for command in (
            'python3 -W "ignore" bin/tool',
            "bash -o pipefail bin/tool",
            "python3 -IBX 'dev' -- 'bin/tool'",
            'python3 -IW"ignore::DeprecationWarning" "bin/tool"',
            'python3 -IBW "ignore" "bin"/tool',
            'bash -euo "pipefail" -- "bin/tool"',
        ):
            desired = {
                "SKILL.md": (False, HEADER + f"Run `{command}`.".encode()),
                "bin/tool": (False, b"run"),
            }
            # A stale receiver file would pass a mere existence check.
            for before in ({}, ROOT | {"bin/tool": (False, b"old")}):
                with (
                    self.subTest(command=command, installed=bool(before)),
                    self.assertRaisesRegex(engine.Stop, "required runtime file"),
                ):
                    skill_delta.build("sample", None, before, desired)

    def test_missing_literal_local_invocations_without_an_inventory(self):
        import engine
        import skill_delta

        for body in (
            "Run scripts/run.py.",
            "Run `bin/tool`.",
            'Execute "${HERMES_SKILL_DIR}/bin/start".',
            "Run `./lib/job`.",
            'python3 -W "ignore" bin/tool',
            'python3 -IBX dev "scripts/hello world.py"',
            "bash -o pipefail bin/tool",
            "bash -euo 'pipefail' -- 'bin/tool'",
            "```sh\n./scripts/start\n```",
        ):
            desired = {"SKILL.md": (False, HEADER + body.encode())}
            with (
                self.subTest(body=body),
                self.assertRaisesRegex(engine.Stop, "required runtime file"),
            ):
                skill_delta.build("sample", None, {}, desired)

    def assert_tool_required(self, body, files=None):
        import engine
        import skill_delta

        desc = {"SKILL.md": (False, HEADER + body.encode())} | (files or {})
        tool = {"bin/tool": (False, b"new")}
        stale = ROOT | {"bin/tool": (False, b"old")}
        with self.subTest(body=body, installed=True):
            # The wrapper, sample and output arguments must not be required.
            skill_delta.build("sample", None, ROOT | tool, desc | tool)
        for before, desired in (({}, desc), ({}, desc | tool), (stale, desc | tool)):
            with (
                self.subTest(
                    body=body, stale=bool(before), incoming="bin/tool" in desired
                ),
                self.assertRaisesRegex(engine.Stop, "required runtime file"),
            ):
                skill_delta.build("sample", None, before, desired)

    def test_interpreter_paths_require_the_script_not_the_wrapper(self):
        for body in (
            "Run `.venv/bin/python3 -I bin/tool`.",
            ".venv/bin/python3 -I bin/tool",
            "- python3 bin/tool",
            "Run `$ .venv/bin/python3 -I bin/tool`.",
            "Run `scripts/node ./result` and `bin/tool`.",
            '"./.venv/bin/python3" -W "ignore" "bin/tool"',
            "Run `./python3 -IB bin/tool`.",
            "Use `venv/bin/bash -o pipefail bin/tool`.",
            "Run `'tools with spaces/bin/python3' 'bin/tool'`.",
            'Run `"/usr/local/bin/python3" -I bin/tool`.',
            'Run `python3 scripts/node ./result && "env/bin/node" bin/tool`.',
            "Run python3 scripts/node ./result then run .venv/bin/python3 bin/tool.",
            "Run `scripts/node ./result` and `.venv/bin/python3 bin/tool`.",
        ):
            self.assert_tool_required(body, {"scripts/node": (False, b"pass")})

    def test_prose_joins_start_new_interpreter_commands(self):
        for body in (
            "Run python3 scripts/setup.py, then bash bin/tool.",
            "Run python3 scripts/setup.py and then bash -o pipefail bin/tool.",
            "Run python3 scripts/setup.py --dry-run then run bash bin/tool.",
            "Run python3 scripts/setup.py, then .venv/bin/python3 -I bin/tool.",
            'Run python3 scripts/setup.py and "bash" -- bin/tool.',
            "Run python3 scripts/setup.py, or 'tools with spaces/bin/python3' -I bin/tool.",
            'Run python3 scripts/setup.py then: "./.venv/bin/python3" -W ignore bin/tool.',
            'Run python3 scripts/setup.py --label "and bash bin/output" then node bin/tool.',
        ):
            self.assert_tool_required(body, {"scripts/setup.py": (False, b"pass")})

    def test_join_words_in_arguments_are_not_command_boundaries(self):
        import skill_delta

        for body in (
            'Run python3 scripts/setup.py --label "first, then bash bin/output".',
            "Run python3 scripts/setup.py 'test and node bin/output'.",
            "Run python3 scripts/setup.py --target bash bin/output.",
            "Run python3 scripts/setup.py --label then bash bin/output.",
            "Run python3 scripts/setup.py --target bash and bin/output.",
            "Run `python3 scripts/setup.py or bash bin/output`.",
        ):
            desired = {
                "SKILL.md": (False, HEADER + body.encode()),
                "scripts/setup.py": (False, b"pass"),
            }
            with self.subTest(body=body):
                self.assertEqual(
                    skill_delta.build("sample", None, {}, desired)[1:], ([], desired)
                )
        self.assert_tool_required("Run python3 -W then bin/tool.")

    def test_example_does_not_hide_a_required_command(self):
        for body in (
            "Example: git status. You must then run `python3 bin/tool`.",
            "Example: git;python3 bin/tool",
            "For example, use `python3 scripts/demo.py`. Run `bash -o pipefail bin/tool`.",
            'For example, run `python3 scripts/demo.py`; then run `python3 -W "ignore" bin/tool`.',
            "e.g. `bash bin/demo` followed by `bash -o pipefail bin/tool`.",
            "Example: python3 scripts/demo.py. Run `python3 bin/tool`.",
            "Example: $ python3 scripts/demo.py. Run `python3 bin/tool`.",
            'Example: $ "python3" scripts/demo.py; .venv/bin/python3 bin/tool',
            'Example: $ `python3 scripts/demo.py` then run `"bash" bin/tool`.',
            "Example: `$ python3 scripts/demo.py` followed by `node bin/tool`.",
            "Example: $ python3 scripts/demo.py && bin/tool",
            "Example: $ python3 scripts/demo.py. $ python3 bin/tool",
            "Example: $ python3 scripts/demo.py. python3 bin/tool",
            "Example: $ python3 scripts/demo.py; $ python3 bin/tool",
            "Example: $ python3 scripts/demo.py. Run `bin/tool`.",
            "Example: `python3 scripts/demo.py`\nRun `python3 bin/tool`.",
            "Examples:\n```sh\npython3 scripts/demo.py\n```\nRun `python3 bin/tool`.",
        ):
            self.assert_tool_required(body)

    def test_sample_program_boundaries_respect_quotes_and_escapes(self):
        for body in (
            'Example: $ "tools with spaces/bin/python3" scripts/demo.py; bash "bin/tool"',
            "Example: run 'tools with spaces/bin/python3' scripts/demo.py; bash 'bin/tool'",
            r'Example: tools\ with\ spaces/bin/python3 scripts/demo.py; bash "bin/tool"',
            'Example: run $ tools/"with spaces"/bin/python3 scripts/demo.py; bash "bin/tool"',
            r'Example: $ "tools \"here\"/bin/python3" scripts/demo.py; bash "bin/tool"',
            'Example: "tools; bash bin/output here/bin/python3" scripts/demo.py; bash "bin/tool"',
        ):
            self.assert_tool_required(body)

    def test_prompt_marks_a_direct_command_after_a_neighbor(self):
        for body in (
            "Example: $ python3 scripts/demo.py. $ bin/tool",
            "Example: `python3 scripts/demo.py`. $ bin/tool",
            'Example: $ python3 scripts/demo.py --label "text. $ bin/output here". $ bin/tool',
            'Example: $ python3 scripts/demo.py --label "text or bash bin/output here". $ bin/tool',
            "Example: $ python3 scripts/demo.py --label or node bin/output. $ bin/tool",
            "Run python3 scripts/setup.py. $ bin/tool",
            "Run python3 scripts/setup.py, $ bin/tool",
            "Run python3 scripts/setup.py: $ bin/tool",
            "Run `python3 scripts/setup.py`. $ bin/tool",
            "Run `python3 scripts/setup.py`. `$ bin/tool`",
            "Run python3 scripts/setup.py, then $ bin/tool",
            'Run python3 scripts/setup.py --label "text. $ bin/output here". $ bin/tool',
            'Run python3 scripts/setup.py. Label: "text. $ bin/output here". $ bin/tool',
            'Run python3 scripts/setup.py. "$" bin/output. $ bin/tool',
            "Run `python3 scripts/setup.py . $ bin/output`. $ bin/tool",
        ):
            self.assert_tool_required(body, {"scripts/setup.py": (False, b"pass")})

    def test_sample_is_not_a_runtime_dependency_even_when_skipped(self):
        import engine
        import skill_delta

        stale = ROOT | {"scripts/demo.py": (False, b"old")}
        for body in (
            "Example: $ python3 scripts/demo.py",
            "Example: `$ python3 scripts/demo.py`",
            "Example:\n```sh\n$ python3 scripts/demo.py\n```",
        ):
            desired = {
                "SKILL.md": (False, HEADER + body.encode()),
                "scripts/demo.py": (True, b"new"),
            }
            with self.subTest(body=body):
                _, warnings, result = skill_delta.build("sample", None, stale, desired)
                self.assertEqual([w["path"] for w in warnings], ["scripts/demo.py"])
                self.assertEqual(result["scripts/demo.py"], stale["scripts/demo.py"])
                desired["SKILL.md"] = (
                    False,
                    HEADER + body.encode() + b"\nRun `scripts/demo.py`.",
                )
                with self.assertRaisesRegex(engine.Stop, "required runtime file"):
                    skill_delta.build("sample", None, stale, desired)

    def test_incomplete_sample_program_cannot_hide_a_skipped_script(self):
        import engine
        import skill_delta

        for program in ('$ "tools with spaces', "run tools/'bad path", "x" * 4096):
            body = f"Example: {program} scripts/demo.py"
            desired = {
                "SKILL.md": (False, HEADER + body.encode()),
                "scripts/demo.py": (True, b"new"),
            }
            with (
                self.subTest(program=program[:20]),
                self.assertRaisesRegex(engine.Stop, "required runtime file"),
            ):
                skill_delta.build("sample", None, {}, desired)

    def test_only_a_closed_sample_can_hide_a_command(self):
        import engine
        import skill_delta

        for body in (
            "Example: `python3 bin/tool",
            "Example: run `bin/tool",
            "Example:\n```sh run `python3 bin/tool`",
            "Examples:\n```sh\npython3 bin/tool",
            "Example:\n~~~~sh\npython3 bin/tool\n~~~",
            "Example:\nRun `python3 bin/tool`.",
            "Example: `git status`\n```sh\npython3 bin/tool\n```",
        ):
            desired = {"SKILL.md": (False, HEADER + body.encode())}
            with (
                self.subTest(body=body),
                self.assertRaisesRegex(engine.Stop, "required runtime file"),
            ):
                skill_delta.build("sample", None, {}, desired)

    def test_external_commands_and_examples_do_not_imply_missing_local_files(self):
        import skill_delta

        body = b"""Run git status, then run `python3 -m pytest`.
Run `/usr/local/bin/tool` and `python3 ~/other/scripts/run.py`.
Run `python3 -c 'print(1)' scripts/data.py` or `bash -c 'echo bin/tool'`.
Run `python3 -W ignore $OTHER/scripts/external.py`.
See `scripts/demo.py` in the example project. See README.md.
Run `python3 -m generator`. See `scripts/demo.py` in the example project.
helper.py is an example file, not a command.
For example, run `python3 scripts/example.py`.
Example: $ python3 scripts/demo.py
Example: $ `python3 scripts/demo.py`
Example: `bash -o pipefail bin/example`
Examples:
```sh
python3 scripts/sample.py
```
"""
        desired = {"SKILL.md": (False, HEADER + body)}
        self.assertEqual(
            skill_delta.build("sample", None, {}, desired)[1:], ([], desired)
        )

    def test_a_script_named_run_does_not_make_its_arguments_scripts(self):
        import skill_delta

        body = b"Run `python3 -IB scripts/run bin/input`."
        desired = {"SKILL.md": (False, HEADER + body), "scripts/run": (False, b"pass")}
        self.assertEqual(
            skill_delta.build("sample", None, {}, desired)[1:], ([], desired)
        )

    def test_interpreter_named_scripts_do_not_make_outputs_required(self):
        import skill_delta

        for command in (
            "python3 scripts/node ./result.txt",
            "python3 scripts/bash ./result.txt",
            'python3 "scripts/node" ./result.txt',
            'python3 "scripts"/node ./result.txt',
            'python3 "${HERMES_SKILL_DIR}"/scripts/node ./result.txt',
            "scripts/node ./result.txt",
            '"./scripts/node" ./result.txt',
            '"${HERMES_SKILL_DIR}/scripts/node" ./result.txt',
            "/usr/bin/python3 scripts/node ./result.txt",
            '"./.venv/bin/python3" -I scripts/node ./result.txt',
            'python3 -W "ignore" scripts/node ./result.txt && bash -o pipefail scripts/bash ./log',
        ):
            desired = {
                "SKILL.md": (False, HEADER + f"Run `{command}`.".encode()),
                "scripts/node": (False, b"pass"),
                "scripts/bash": (False, b"pass"),
            }
            with self.subTest(command=command):
                self.assertEqual(
                    skill_delta.build("sample", None, {}, desired)[1:], ([], desired)
                )

    def test_command_arguments_are_not_new_invocations(self):
        import skill_delta

        for command in (
            'python3 scripts/generate.py --target "node" ./result.txt',
            "python3 scripts/generate.py --target node ./result.txt",
            "python3 scripts/generate.py '/usr/bin/bash' ./result.txt",
            'python3 scripts/generate.py "node ./result.txt"',
            'scripts/generate.py --target "ruby" ./result.txt',
            'python3 scripts/generate.py --label "a; node ./result.txt"',
            'python3 scripts/generate.py --label "then run node ./result.txt"',
            "python3 scripts/generate.py --target ruby, node ./result.txt",
            "python3 -m generator --target node ./result.txt",
            'python3 scripts/generate.py && bash scripts/next --target "perl" ./result.txt',
        ):
            desired = {
                "SKILL.md": (False, HEADER + f"Run `{command}`.".encode()),
                "scripts/generate.py": (False, b"pass"),
                "scripts/next": (False, b"pass"),
            }
            with self.subTest(command=command):
                self.assertEqual(
                    skill_delta.build("sample", None, {}, desired)[1:], ([], desired)
                )

    def test_absolute_and_subsequent_interpreters_still_require_their_scripts(self):
        import engine
        import skill_delta

        for body in (
            'Run `/usr/bin/python3 -W "ignore" "bin/tool"`.',
            'Run `"/usr/bin/python3" -W "ignore" bin/tool`.',
            ">Run `./lib/job`.",
            ">python3 bin/tool",
            "Run `python3 scripts/node && /bin/bash -o pipefail bin/tool`.",
            "Run `bash scripts/node` and `node ./lib/job`.",
        ):
            desired = {
                "SKILL.md": (False, HEADER + body.encode()),
                "scripts/node": (False, b"pass"),
            }
            with (
                self.subTest(body=body),
                self.assertRaisesRegex(engine.Stop, "required runtime file"),
            ):
                skill_delta.build("sample", None, {}, desired)

    def test_readme_and_substrings_are_not_runtime_requirements(self):
        import skill_delta

        body = b"See README.md and docs/help.md. Run `python scripts/helper.py` (not helper.py.bak)."
        desired = {
            "SKILL.md": (False, HEADER + body),
            "scripts/helper.py": (False, b"pass"),
            "helper.py": (False, b"unrelated"),
            "README.md": (False, b"read"),
            "docs/help.md": (False, b"guide"),
        }
        ops, warnings, effective = skill_delta.build("sample", None, {}, desired)
        self.assertEqual(
            [w["path"] for w in warnings], ["README.md", "docs/help.md", "helper.py"]
        )
        self.assertEqual(effective.keys(), {"SKILL.md", "scripts/helper.py"})
        self.assertEqual([op["action"] for op in ops], ["create", "write_file"])

    def test_required_runtime_files_stop_the_entire_plan_without_echoing_content(self):
        import engine
        import skill_delta

        for path, content, body in (
            ("helper.py", (False, b"print(1)"), b"Run `python3 helper.py --version`."),
            ("bin/start", (False, b"run"), b'Execute "${HERMES_SKILL_DIR}/bin/start".'),
            ("scripts/launch.sh", (True, b"run"), b"`$S/scripts/launch.sh`"),
            ("scripts/data.py", (False, b"\xff"), b"Use scripts/data.py."),
            ("lib/job", (False, b"run"), b"Run `./lib/job`"),
        ):
            desired = {"SKILL.md": (False, HEADER + body), path: content}
            with self.subTest(path=path):
                with self.assertRaisesRegex(engine.Stop, "required") as stop:
                    skill_delta.build("sample", None, {}, desired)
                self.assertNotIn(path, str(stop.exception))
        current = {
            "SKILL.md": (False, HEADER + b"python helper.py"),
            "helper.py": (False, b"old"),
        }
        with self.assertRaises(engine.Stop):
            skill_delta.build(
                "sample", None, current, current | {"helper.py": (False, b"new")}
            )
        self.assertEqual(
            skill_delta.build("sample", None, current, current), ([], [], current)
        )

    def test_removal_needs_readable_text_but_does_not_change_executable_mode(self):
        import skill_delta

        before = ROOT | {"assets/data": (False, b"\xff"), "scripts/run": (True, b"run")}
        ops, warnings, effective = skill_delta.build("sample", None, before, ROOT)
        self.assertEqual(
            ops,
            [{"name": "sample", "action": "remove_file", "file_path": "scripts/run"}],
        )
        self.assertEqual(
            [(w["path"], w["change"]) for w in warnings], [("assets/data", "removed")]
        )
        self.assertEqual(effective, ROOT | {"assets/data": before["assets/data"]})

    def test_no_truncation_or_split_above_native_limit(self):
        import engine
        import skill_delta
        from tools import skill_manager_batch

        with patch.object(skill_manager_batch, "_BATCH_MAX_OPS", 2):
            desired = ROOT | {"scripts/a": (False, b"a"), "docs/b": (False, b"b")}
            ops, warnings, _ = skill_delta.build("sample", None, {}, desired)
            self.assertEqual((len(ops), len(warnings)), (2, 1))
            desired["scripts/c"] = (False, b"c")
            with self.assertRaisesRegex(engine.Stop, "batch"):
                skill_delta.build("sample", None, {}, desired)

    def test_no_unsafe_target_or_category(self):
        import engine
        import skill_delta

        for name, category in (("../other", None), ("sample", "cat/other")):
            with (
                self.subTest(name=name, category=category),
                self.assertRaises(engine.Stop),
            ):
                skill_delta.build(name, category, {}, ROOT)

    def test_native_denial_is_not_a_skip_and_does_not_echo_provider_text(self):
        import engine
        import skill_delta
        from tools import skill_manager_tool as native

        denied = ROOT | {"scripts/denied": (False, b"data")}
        with patch.object(native, "_validate_file_path", return_value="private denial"):
            for old, new in ((ROOT, denied), (denied, ROOT)):
                with self.assertRaises(engine.Stop) as stop:
                    skill_delta.build("sample", None, old, new)
                self.assertNotIn("private", str(stop.exception))
            self.assertEqual(
                skill_delta.build("sample", None, denied, denied), ([], [], denied)
            )

    def test_unsafe_paths_and_catalog_markers_block_even_under_unsupported_roots(self):
        import engine
        import skill_delta

        for path in (
            "skill.MD",
            "docs/SKILL.md",
            "scripts/sub/skill.md",
            "scripts/./x",
            "scripts//x",
            "scripts/../x",
            "scripts/.git/config",
            "/docs/manual",
            "docs\\bad",
            ".hermes-catalog.json",
            "docs/.HERMES-CATALOG.JSON",
            "assets/.Hermes-Catalog.Json/x",
            "templates/.hermes-catalog.json. ",
        ):
            with self.subTest(path=path):
                with self.assertRaises(engine.Stop) as stop:
                    skill_delta.build(
                        "sample", None, ROOT, ROOT | {path: (False, b"private")}
                    )
                self.assertNotIn(path, str(stop.exception))
        with self.assertRaises(engine.Stop):
            skill_delta.build(
                "sample",
                None,
                ROOT | {"assets/.hermes-catalog.json": (False, b"x")},
                ROOT,
            )

    def test_descriptor_is_required_and_must_be_representable(self):
        import engine
        import skill_delta

        for desired in (
            {},
            {"scripts/a": (False, b"a")},
            {"SKILL.md": (True, HEADER)},
            {"SKILL.md": (False, b"\xff")},
            {"SKILL.md": (False, b"")},
            {"SKILL.md": (False, HEADER + b"a" * 100_001)},
        ):
            with self.subTest(), self.assertRaisesRegex(engine.Stop, "SKILL.md"):
                skill_delta.build("sample", None, ROOT, desired)
        with self.assertRaises(engine.Stop):
            skill_delta.build("sample", None, {"scripts/a": (False, b"a")}, ROOT)

    def test_opaque_and_oversized_files_are_not_rewritten(self):
        import skill_delta
        from tools import skill_manager_tool as native

        before = ROOT | {"assets/old": (False, b"\xff"), "assets/data": (False, b"old")}
        desired = ROOT | {
            "assets/old": (False, b"replacement"),
            "assets/data": (False, b"\xff"),
            "assets/nul": (False, b"a\0b"),
            "assets/large": (False, b"a" * 101),
            "assets/multibyte": (False, "é".encode() * 52),
            "assets/exact": (False, b"a" * 100),
        }
        with (
            patch.object(native, "MAX_SKILL_CONTENT_CHARS", 100),
            patch.object(native, "MAX_SKILL_FILE_BYTES", 102),
        ):
            ops, warnings, effective = skill_delta.build(
                "sample", None, before, desired
            )
        self.assertEqual([op["file_path"] for op in ops], ["assets/exact"])
        self.assertEqual(
            {w["path"] for w in warnings}, desired.keys() - {"SKILL.md", "assets/exact"}
        )
        self.assertEqual(effective, before | {"assets/exact": desired["assets/exact"]})

    def test_mode_changes_skipped_but_existing_executable_content_edit_supported(self):
        import skill_delta

        before = ROOT | {
            "scripts/start": (True, b"old"),
            "scripts/add-bit": (False, b"same"),
            "scripts/drop-bit": (True, b"old"),
        }
        desired = ROOT | {
            "scripts/start": (True, b"new"),
            "scripts/add-bit": (True, b"same"),
            "scripts/drop-bit": (False, b"new"),
            "scripts/new": (True, b"new"),
        }
        ops, warnings, effective = skill_delta.build("sample", None, before, desired)
        self.assertEqual(
            ops,
            [
                {
                    "action": "write_file",
                    "name": "sample",
                    "file_path": "scripts/start",
                    "file_content": "new",
                }
            ],
        )
        self.assertEqual(
            [w["path"] for w in warnings],
            ["scripts/add-bit", "scripts/drop-bit", "scripts/new"],
        )
        self.assertEqual(effective, before | {"scripts/start": (True, b"new")})

    def test_receiver_directories_are_dynamic_even_when_empty(self):
        import skill_delta
        from tools import skill_manager_tool as native

        files = {
            f"{folder}/one": (False, b"a")
            for folder in ("assets", "templates", "scripts", "references", "docs")
        }
        desired = ROOT | files
        for folders in ({"docs"}, set(), None, ...):
            with (
                self.subTest(folders=folders),
                patch.object(native, "ALLOWED_SUBDIRS", folders),
            ):
                if folders is ...:
                    del native.ALLOWED_SUBDIRS
                allowed = (
                    {"assets", "templates", "scripts", "references"}
                    if folders is ... or folders is None
                    else folders
                )
                ops, warnings, effective = skill_delta.build(
                    "sample", None, ROOT, desired
                )
                expected = {f"{folder}/one" for folder in allowed}
                self.assertEqual({op["file_path"] for op in ops}, expected)
                self.assertEqual({w["path"] for w in warnings}, files.keys() - expected)
                self.assertEqual(effective.keys(), expected | ROOT.keys())

    def test_optional_unsupported_delta_keeps_receiver_bytes(self):
        import skill_delta

        before = ROOT | {"README.md": (False, b"local"), "docs/manual": (False, b"old")}
        desired = ROOT | {
            "README.md": (False, b"new"),
            "LICENSE": (False, b"notice"),
            "references/part/guide": (False, b"details"),
        }
        original = before.copy(), desired.copy()
        ops, warnings, effective = skill_delta.build("sample", None, before, desired)
        self.assertEqual((before, desired), original)
        self.assertEqual([op["file_path"] for op in ops], ["references/part/guide"])
        self.assertEqual(
            effective, before | {"references/part/guide": (False, b"details")}
        )
        self.assertEqual(
            [(w["path"], w["change"]) for w in warnings],
            [
                ("LICENSE", "added"),
                ("README.md", "modified"),
                ("docs/manual", "removed"),
            ],
        )
        for warning in warnings:
            self.assertEqual(set(warning), {"path", "change", "reason"})
            self.assertTrue(warning["reason"])

    def test_create_first_and_only_create_takes_category(self):
        import skill_delta
        from tools.skill_manager_batch import _op_shape_error

        for category in (None, "office"):
            desired = {"assets/icon.svg": (False, b"<svg/>")} | ROOT
            ops, warnings, effective = skill_delta.build(
                "sample", category, {}, desired
            )
            create = {
                "action": "create",
                "name": "sample",
                "content": ROOT["SKILL.md"][1].decode(),
            }
            if category:
                create["category"] = category
            self.assertEqual(
                ops,
                [
                    create,
                    {
                        "name": "sample",
                        "action": "write_file",
                        "file_path": "assets/icon.svg",
                        "file_content": "<svg/>",
                    },
                ],
            )
            self.assertFalse(warnings)
            self.assertEqual(effective, desired)
            for op in ops:
                self.assertIsNone(_op_shape_error(op["action"], op))

    def test_update_only_changed_files(self):
        import skill_delta

        kept = {
            "README.md": (False, b"notes"),
            "docs/guide.md": (False, b"guide"),
            "assets/data": (False, b"\xff\0"),
            "scripts/start": (True, b"run"),
            "references/long": (False, b"x" * 100_001),
        }
        before = ROOT | kept | {"references/old": (False, b"gone")}
        desired = kept | {
            "scripts/new": (False, b""),
            "SKILL.md": (False, HEADER + "Résumé.\r\n".encode()),
        }
        original = before.copy(), desired.copy()
        ops, warnings, effective = skill_delta.build("sample", "tools", before, desired)
        self.assertEqual((before, desired), original)
        self.assertEqual((warnings, effective), ([], desired))
        self.assertEqual(
            ops,
            [
                {
                    "name": "sample",
                    "action": "patch",
                    "content": desired["SKILL.md"][1].decode(),
                },
                {
                    "name": "sample",
                    "action": "remove_file",
                    "file_path": "references/old",
                },
                {
                    "name": "sample",
                    "action": "write_file",
                    "file_path": "scripts/new",
                    "file_content": "",
                },
            ],
        )
        self.assertEqual(
            skill_delta.build("sample", None, desired, desired), ([], [], desired)
        )
