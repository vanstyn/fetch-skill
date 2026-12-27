"""Static setup leads for inspection; separate, receiver-only offline CLI."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath

# Name only public tools in this receiver vocabulary, not arbitrary peer tokens.
# fmt: off
_ENGINES = {"chromium", "firefox", "google-chrome", "chromedriver", "geckodriver"}
_POPPLER = {"pdftotext", "pdftoppm", "pdftocairo", "pdfinfo", "pdfimages"}
_COMMANDS = _ENGINES | _POPPLER | {
    "python", "python3", "node", "npm", "npx", "pnpm", "yarn", "pip", "pip3", "uv", "git",
    "gh", "jq", "curl", "wget", "rg", "fd", "sqlite3", "ffmpeg", "ffprobe", "magick",
    "convert", "pandoc", "bash", "sh", "zsh", "pwsh", "ruby", "go", "cargo", "osascript",
    "pbcopy", "pbpaste", "xcrun", "open", "xdg-open", "tesseract", "gs", "qpdf", "mutool",
    "playwright", "mitmproxy", "docker", "make", "cmake", "pkg-config", "tar", "unzip", "zip",
}
_BROWSERS = {"playwright", "selenium", "camoufox", "puppeteer", "pyppeteer", "browser-use"}
_PDF = {"pypdf", "pypdf2", "pymupdf", "pdfplumber", "reportlab", "pdf2image", "pdfminer.six",
        "pikepdf", "fpdf2", "poppler"}
_PACKAGES = _BROWSERS | _PDF | {
    "requests", "httpx", "aiohttp", "urllib3", "certifi", "lxml", "beautifulsoup4", "pyyaml",
    "numpy", "pandas", "pillow", "openpyxl", "python-docx", "rich", "click", "typer", "pydantic",
    "psutil", "pytest", "mitmproxy", "tesseract", "ffmpeg", "imagemagick", "ripgrep", "jq",
}
_TOOL_COMMANDS = _ENGINES | _POPPLER | {"mitmproxy"}
_TOOL_PACKAGES = _BROWSERS | _PDF | {"mitmproxy"}
_ENTRY = {".py": "python3", ".sh": "sh", ".bash": "bash", ".zsh": "zsh", ".ps1": "pwsh",
          ".js": "node", ".mjs": "node"}
# fmt: on


def _names(values, vocabulary):
    for item in values if isinstance(values, list) else [values]:
        if isinstance(item, dict):
            item = item.get("name")
        if isinstance(item, str):
            name = re.split(r"[<=>!~\[]", item, maxsplit=1)[0].strip().lower()
            if name in vocabulary:
                yield name


def _scan(files, evidence, packages, commands):
    for path, (executable, raw) in files.items():
        p = PurePosixPath(path)
        if (
            path == "references/transfer-notes.md"
            or p.name.startswith("test_")
            or {"tests", "test", "fixtures", "vendor"}.intersection(p.parts)
        ):
            continue
        suffix = p.suffix.lower()
        if suffix not in {*_ENTRY, ".md", ".txt", ".toml", ".json"} and not (
            executable and raw.startswith(b"#!")
        ):
            continue
        if len(raw) > 131072:
            evidence.add("partial-scan")
        text = raw[:131072].decode(errors="replace")
        words = set(re.findall(r"[a-z0-9_-]+", text.lower()))
        if suffix in _ENTRY:
            evidence.add("entry-point")
            commands.add(_ENTRY[suffix])
        if suffix == ".py":
            for hit in re.finditer(
                r"(?m)^[ \t]*(?:from|import)[ \t]+([A-Za-z0-9_]+)", text
            ):
                evidence.add("python-import")
                module = hit[1].lower()
                name = {
                    "yaml": "pyyaml",
                    "pil": "pillow",
                    "bs4": "beautifulsoup4",
                    "fitz": "pymupdf",
                }.get(module, module)
                if name in _PACKAGES:
                    packages.add(name)
        if p.name.startswith("requirements") or p.name in {
            "pyproject.toml",
            "package.json",
        }:
            packages.update(_PACKAGES & words)
        if suffix in (".sh", ".bash", ".zsh", ".ps1") or (
            suffix not in _ENTRY and text.startswith("#!")
        ):
            evidence.add("shell")
            commands.update(_COMMANDS & words)
        for hit in re.finditer(r"\bwork/[A-Za-z0-9_.*-]+\.(py|sh|js|ps1)\b", text):
            if hit[0] not in files:
                evidence.add("work-programs")
                commands.add(_ENTRY["." + hit[1]])
        if words & (_TOOL_COMMANDS | _TOOL_PACKAGES):
            evidence.add("tool-mention")
            commands.update(_TOOL_COMMANDS & words)
            packages.update(_TOOL_PACKAGES & words)


def plan(files, transfer):
    """Only inspect already supplied bytes. No PATH, imports of peer code or I/O."""
    from sources import parsed_header  # The standalone CLI needs only the stdlib.

    fm = parsed_header(files)[0]
    evidence = set(transfer["setup_fields"])
    commands, packages, categories = set(), set(), set()
    for header in (fm, fm.get("metadata", {}).get("hermes") or {}):
        if header.get("config"):
            evidence.add("config")
        for key in ("required_commands", "required_packages", "deps", "prerequisites"):
            value = header.get(key)
            if not value:
                continue
            evidence.add(key)
            if isinstance(value, dict):
                for field in ("commands", "bins", "required_commands"):
                    commands.update(_names(value.get(field), _COMMANDS))
                for field in ("packages", "python", "pip", "npm", "brew", "apt"):
                    packages.update(_names(value.get(field), _PACKAGES))
            else:
                if key != "required_packages":
                    commands.update(_names(value, _COMMANDS))
                if key != "required_commands":
                    packages.update(_names(value, _PACKAGES))
    evidence.update(transfer["signals"].keys() - {"macos", "windows", "linux"})
    _scan(files, evidence, packages, commands)
    if evidence & {"external-project", "work-programs"}:
        categories.add("external-project")
    if (
        commands & _ENGINES
        or packages & _BROWSERS
        or evidence & {"browser-profile", "interactive"}
    ):
        categories.add("browser")
    if commands & _POPPLER or "pdf2image" in packages:
        packages.add("poppler")
    if packages & _PDF:
        categories.add("pdf")
    if evidence & {
        "config",
        "required_environment_variables",
        "required_credential_files",
    }:
        categories.add("configuration")
    if commands or "required_commands" in evidence:
        categories.add("commands")
    if packages or evidence & {"deps", "required_packages", "package-manifest"}:
        categories.add("packages")
    return {
        "needed": bool(evidence or categories),
        "categories": sorted(categories),
        "evidence": sorted(evidence),
        "commands": sorted(commands),
        "packages": sorted(packages),
        "external_program_hints": transfer["external_program_hints"],
        "verification": "not run",
    }


# Verify Python's actual install scheme *before* even bootstrapping pip.
_ISOLATED = """
import site, sys, sysconfig
from pathlib import Path
root = Path(sys.argv[1])
valid = (sys.prefix != sys.base_prefix and Path(sys.prefix).resolve() == root
         and not site.ENABLE_USER_SITE
         and 'include-system-site-packages = false' in (root / 'pyvenv.cfg').read_text().lower().splitlines()
         and all(Path(sysconfig.get_path(k)).resolve().is_relative_to(root)
                 for k in ('scripts', 'purelib', 'platlib', 'data')))
sys.exit(0 if valid else 1)
"""


_MAX_BYTES = 256 * 1024 * 1024


def _stage(tmp, wheels):
    # Snapshot once. Give pip only these private copies, never the original paths.
    urls = []
    remaining = _MAX_BYTES
    for source, pin in wheels:
        path = Path(source)
        if not (
            re.fullmatch(r"[0-9a-f]{64}", pin)
            and re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.+-]{1,200}\.whl", path.name)
            and path.is_absolute()
            and path.resolve(strict=True) == path
            and path.is_file()
            and "skills" not in path.as_posix().casefold().split("/")
        ):
            raise SystemExit("Expected a local regular wheel and exact SHA256.")
        dest = tmp / path.name
        digest = hashlib.sha256()
        with path.open("rb") as src, dest.open("xb") as dst:
            while chunk := src.read(1024 * 1024):
                remaining -= len(chunk)
                if remaining < 0:
                    raise SystemExit("Combined wheel size limit exceeded.")
                digest.update(chunk)
                dst.write(chunk)
        if digest.hexdigest() != pin:
            raise SystemExit("Wheel pin mismatch.")
        urls.append(f"{dest.as_uri()}#sha256={pin}")
    return urls


def _venv(name, wheels):
    if __name__ != "__main__":
        raise SystemExit("Provision only via standalone CLI.")
    home = Path(os.getenv("HERMES_HOME", ""))
    if not (
        re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name)
        and len(wheels) <= 32
        and home.is_absolute()
        and home.resolve(strict=True) == home
        and "skills" not in home.as_posix().casefold().split("/")
        and home.stat().st_uid == os.getuid()
        and not home.stat().st_mode & 0o022
        and (home / "skills").is_dir()
        and not (home / "skills").is_symlink()
    ):
        raise SystemExit("Invalid environment name or receiver profile.")
    base = home / "provision"
    base.mkdir(mode=0o700, exist_ok=True)
    if (
        base.is_symlink()
        or base.stat().st_uid != os.getuid()
        or base.stat().st_mode & 0o077
    ):
        raise SystemExit("Expected a private local provisioning directory.")
    root = base / name
    python = root / "bin/python3"
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        urls = _stage(Path(tmp), wheels)
        env = {
            "HOME": tmp,
            "TMPDIR": tmp,
            "PATH": os.defpath,
            "PIP_CONFIG_FILE": os.devnull,
        }

        def run(exe, *args):
            subprocess.run(
                [exe, "-I", "-B", *args],
                cwd=tmp,
                env=env,
                check=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=90,
            )

        # Exclusive: never reuse or remove an existing environment.
        root.mkdir(mode=0o700)
        try:
            run(sys.executable, "-m", "venv", "--without-pip", root)
            run(python, "-c", _ISOLATED, root)
            run(python, "-m", "ensurepip", "--default-pip")
            run(
                python,
                "-m",
                "pip",
                "--isolated",
                "--disable-pip-version-check",
                "--no-cache-dir",
                "--no-input",
                "--require-virtualenv",
                "install",
                "--no-index",
                "--no-deps",
                "--force-reinstall",
                "--require-hashes",
                "--only-binary=:all:",
                "--no-compile",
                *urls,
            )
        except BaseException:
            shutil.rmtree(root)
            raise
    return {"isolated": True, "installed": len(urls)}


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "Invalid local arguments; see --help.\n")


def _main():
    if __name__ != "__main__" or not sys.flags.isolated:
        raise SystemExit("Use a trusted local python3 -I -B and this standalone CLI.")
    parser = _Parser(allow_abbrev=False)
    modes = parser.add_subparsers(dest="mode", required=True)
    check = modes.add_parser("check", help="check bare names on PATH without executing")
    check.add_argument("commands", nargs="+")
    create = modes.add_parser(
        "venv", allow_abbrev=False, help="create a fresh offline environment"
    )
    create.add_argument("name")
    create.add_argument("--approved", action="store_true", required=True)
    create.add_argument(
        "--wheel", nargs=2, metavar=("FILE", "SHA256"), action="append", required=True
    )
    args = parser.parse_args()
    if args.mode == "check":
        if len(args.commands) > 64 or not all(
            re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.+-]{0,63}", cmd)
            for cmd in args.commands
        ):
            parser.error("invalid commands")
        paths = os.getenv("PATH", os.defpath).split(os.pathsep)
        path = os.pathsep.join(p for p in paths if os.path.isabs(p))
        return {
            "available": [bool(shutil.which(cmd, path=path)) for cmd in args.commands]
        }
    os.umask(0o077)
    return _venv(args.name, args.wheel)


if __name__ == "__main__":
    try:
        print(json.dumps(_main()))
    except (OSError, RuntimeError, subprocess.SubprocessError):
        raise SystemExit(
            "Local provisioning failed; verify destination, pins, Python and ensurepip."
        )
