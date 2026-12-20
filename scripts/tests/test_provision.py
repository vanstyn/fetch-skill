"""Inert inventory and standalone receiver setup, entirely in local fixtures."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))


def inventory(meta="", body="", **extra):
    import continuity
    import provision

    skill = f"---\nname: fixture\ndescription: Offline fixture.\n{meta}---\n{body}"
    files = {k: (False, v.encode()) for k, v in {"SKILL.md": skill, **extra}.items()}
    return provision.plan(files, continuity.profile(files))


class Inventory(unittest.TestCase):
    def test_bounded_declaration_leads_not_setup_instructions(self):
        self.assertFalse(inventory()["needed"])
        summary = inventory("""required_commands: [jq, 'bash -c HIDDEN', ../HIDDEN, HIDDEN]
required_environment_variables: [HIDDEN]
metadata:
  hermes:
    deps:
      pip: ['requests>=2', 'HIDDEN @ file:///HIDDEN']
    prerequisites:
      commands: [ffmpeg]
    config: [{key: HIDDEN}]
""")
        self.assertTrue(summary["needed"])
        self.assertEqual(summary["commands"], ["ffmpeg", "jq"])
        self.assertEqual(summary["packages"], ["requests"])
        self.assertIn("configuration", summary["categories"])
        self.assertIn("required_commands", summary["evidence"])
        self.assertNotIn("HIDDEN", json.dumps(summary))

    def test_cross_check_private_code_prose_and_manifests_without_execution(self):
        extra = {
            "scripts/HIDDEN.py": "from camoufox.sync_api import Camoufox\nimport pypdf\nraise SystemExit",
            "scripts/HIDDEN.sh": "#!/bin/bash\npdftotext -raw HIDDEN.pdf -",
            "requirements.txt": "playwright==1.0\nhttpx>=0.1\n",
            "tests/example.py": "import selenium",
        }
        body = "Run ~/HIDDEN/work/HIDDEN.py in a fresh profile."
        report = inventory(body=body, **extra)
        self.assertEqual(report, inventory(body=body, **dict(reversed(extra.items()))))
        self.assertTrue(report["needed"])
        self.assertEqual(
            report["packages"], ["camoufox", "httpx", "playwright", "poppler", "pypdf"]
        )
        self.assertTrue({"python3", "bash", "pdftotext"} <= set(report["commands"]))
        self.assertTrue(
            {"browser", "pdf", "external-project"} <= set(report["categories"])
        )
        self.assertTrue(
            {"package-manifest", "work-programs", "python-import", "shell"}
            <= set(report["evidence"])
        )
        self.assertEqual(report["external_program_hints"], 1)
        self.assertNotIn("HIDDEN", json.dumps(report))

    def test_unlisted_requirements_and_external_entrypoints_still_need_review(self):
        self.assertTrue(inventory("deps: [unknown-dep]\n")["needed"])
        unknown = inventory("required_commands: [custom-tool]\n")
        self.assertIn("commands", unknown["categories"])
        self.assertNotIn("custom-tool", json.dumps(unknown))
        self.assertIn(
            "mitmproxy", inventory(body="Use mitmproxy with Playwright")["packages"]
        )
        self.assertTrue(inventory("", "Run work/*.py")["needed"])
        self.assertTrue(inventory(**{"app.py": "import unknown_module"})["needed"])
        self.assertIn("native-code", inventory(body="uses ctypes")["evidence"])
        self.assertFalse(inventory(**{"fixtures/x.py": "import pypdf"})["needed"])
        self.assertNotIn(
            "external-project",
            inventory(body="work/run.py", **{"work/run.py": "pass"})["categories"],
        )

    def test_browser_and_pdf_tool_mentions_work_without_transfer_signals(self):
        result = inventory(body="Use selenium with chromium and pdftotext.")
        self.assertTrue(result["needed"])
        self.assertEqual(result["commands"], ["chromium", "pdftotext"])
        self.assertEqual(
            result["categories"], ["browser", "commands", "packages", "pdf"]
        )

    def test_flat_declarations_and_undisclosed_custom_requirements(self):
        result = inventory(
            "prerequisites: [git, python3, pdftoppm, HIDDEN]\ndeps: [PyYAML]\n"
        )
        self.assertEqual(result["commands"], ["git", "pdftoppm", "python3"])
        self.assertEqual(result["packages"], ["poppler", "pyyaml"])
        self.assertNotIn("HIDDEN", json.dumps(result))

    def test_manifest_leads_and_literal_external_paths(self):
        result = inventory(
            body="Run work/Local.py",
            **{
                "work/Local.py": "pass",
                "pyproject.toml": '[project]\ndependencies = ["requests>=2"]',
            },
        )
        self.assertEqual(result["packages"], ["requests"])
        self.assertNotIn("external-project", result["categories"])


class OfflineCLI(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="receiver setup ")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        (self.home / "skills").mkdir()
        self.env = {
            "HOME": str(self.home),
            "HERMES_HOME": str(self.home),
            "TMPDIR": str(self.home),
            "PATH": f"{self.home}:/usr/bin:/bin",
        }
        self.python = "/usr/bin/python3" if sys.platform == "darwin" else sys.executable

    def cli(self, *args, error=False):
        p = subprocess.run(
            [self.python, "-I", "-B", SCRIPTS / "provision.py", *args],
            cwd=self.home,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=100,
            check=False,
        )
        if error:
            self.assertNotEqual(p.returncode, 0)
            self.assertNotIn(str(self.home), p.stdout + p.stderr)
        else:
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertTrue(p.stdout, "missing CLI report")
            return json.loads(p.stdout)

    def test_command_check_never_executes_or_creates_a_prefix(self):
        program = self.home / "fixture-tool"
        program.write_text("#!/bin/sh\ntouch ran\n")
        program.chmod(0o700)
        self.assertEqual(
            self.cli("check", "fixture-tool", "absent-demo-tool"),
            {"available": [True, False]},
        )
        self.cli("check", "./fixture-tool", error=True)
        self.cli("check", "fixture-tool; touch ran", error=True)
        self.assertFalse((self.home / "ran").exists())
        self.assertFalse((self.home / "provision").exists())

    def wheel(self):
        wheel = self.home / "local_demo-1.0-py3-none-any.whl"
        info = "local_demo-1.0.dist-info"
        with zipfile.ZipFile(wheel, "w") as z:
            z.writestr("local_demo.py", "VALUE = 'only a fixture'\n")
            z.writestr(
                info + "/METADATA",
                "Metadata-Version: 2.1\nName: local-demo\nVersion: 1.0\n",
            )
            z.writestr(
                info + "/WHEEL",
                "Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
            )
            record = info + "/RECORD"
            z.writestr(record, "".join(x + ",,\n" for x in z.namelist() + [record]))
        return wheel, hashlib.sha256(wheel.read_bytes()).hexdigest()

    def test_real_offline_wheel_install_and_no_reuse(self):
        args = ("venv", "demo", "--approved", "--wheel", *self.wheel())
        self.env.update(PIP_TARGET=str(self.home / "escape"), PYTHONPATH=str(self.home))
        (self.home / "sitecustomize.py").write_text("open('ran', 'w').close()")
        self.assertEqual(self.cli(*args), {"installed": 1, "isolated": True})
        dest = self.home / "provision" / "demo"
        self.assertEqual(dest.parent.stat().st_mode & 0o077, 0)
        self.assertFalse((self.home / "escape").exists())
        self.assertFalse((self.home / "ran").exists())
        self.cli(*args, error=True)
        out = subprocess.check_output(
            [
                dest / "bin/python3",
                "-I",
                "-B",
                "-c",
                "import sys, local_demo; print(sys.prefix, sys.prefix != sys.base_prefix, local_demo.VALUE, sep='|')",
            ],
            cwd=self.home,
            env=self.env,
            text=True,
            timeout=10,
        )
        self.assertEqual(out.strip(), f"{dest}|True|only a fixture")
        subprocess.run(
            [dest / "bin/python3", "-I", "-B", "-m", "pip", "check"],
            env=self.env,
            cwd=self.home,
            check=True,
            capture_output=True,
            timeout=15,
        )

    def test_requires_standalone_approval_and_exact_unchanged_wheels(self):
        import provision

        with self.assertRaisesRegex(SystemExit, "standalone"):
            provision._venv("invalid/name", [])
        path, digest = self.wheel()
        self.cli("venv", "demo", "--wheel", path, digest, error=True)
        create = ("venv", "demo", "--approved", "--wheel")
        self.cli(*create, path, error=True)
        self.cli(*create, path, digest[:8], error=True)
        self.cli(*create, "https://example.invalid/demo.whl", digest, error=True)
        self.cli(*create, path.name, digest, error=True)
        alias = self.home / "alias.whl"
        alias.symlink_to(path)
        self.cli(*create, alias, digest, error=True)
        path.write_bytes(path.read_bytes() + b"changed")
        self.cli(*create, path, digest, error=True)
        self.assertFalse((self.home / "provision/demo").exists())

    def test_private_receiver_scope_no_linked_roots_or_escapes(self):
        flags = ("--approved", "--wheel", *self.wheel())
        outside = self.home / "skills"
        # Derive the escape from the fixture directory, not a literal peer skill link.
        escape = Path("..") / outside.name / "demo"
        for name in (str(escape), str(outside / "demo"), "a/b", "."):
            self.cli("venv", name, *flags, error=True)
        base = self.home / "provision"
        base.symlink_to(outside)
        self.cli("venv", "demo", *flags, error=True)
        base.unlink()
        base.mkdir()
        base.chmod(0o755)
        self.cli("venv", "demo", *flags, error=True)
        base.chmod(0o700)
        (base / "demo").symlink_to(outside)
        self.cli("venv", "demo", *flags, error=True)
        self.assertTrue((base / "demo").is_symlink())
        self.assertEqual(list(outside.iterdir()), [])

    def test_staging_budget_applies_to_all_wheels(self):
        from unittest.mock import patch

        import provision

        path, pin = self.wheel()
        other = self.home / "second-1.0-py3-none-any.whl"
        other.write_bytes(path.read_bytes())
        stage = self.home / "stage"
        stage.mkdir()
        with (
            patch.object(provision, "_MAX_BYTES", path.stat().st_size),
            self.assertRaisesRegex(SystemExit, "size"),
        ):
            provision._stage(stage, [(path, pin), (other, pin)])

    def test_failed_install_removes_only_fresh_destination(self):
        path, _ = self.wheel()
        path.write_bytes(b"not a wheel")
        pin = hashlib.sha256(path.read_bytes()).hexdigest()
        self.cli("venv", "demo", "--approved", "--wheel", path, pin, error=True)
        self.assertEqual(list((self.home / "provision").iterdir()), [])

    def test_isolation_probe_rejects_system_packages(self):
        import provision

        root = self.home / "insecure"
        subprocess.run(
            [
                self.python,
                "-I",
                "-B",
                "-m",
                "venv",
                "--without-pip",
                "--system-site-packages",
                root,
            ],
            check=True,
            cwd=self.home,
            env=self.env,
            timeout=20,
        )
        result = subprocess.run(
            [root / "bin/python3", "-I", "-B", "-c", provision._ISOLATED, root],
            check=False,
            cwd=self.home,
            env=self.env,
            timeout=10,
        )
        self.assertEqual(result.returncode, 1)
