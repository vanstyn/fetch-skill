"""Conservative checks, never secret extraction. A passing scan is NOT a trust decision."""

import json
import re
import sys
from pathlib import Path

import engine as e
from engine import MAX_SIZE, Stop, check, git, text
from sources import NAME, name_ok, parsed_header

CREDENTIAL_PATTERN = re.compile(
    rb"(?im)-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----|"
    rb"(?:gh[pousr]_|sk-(?:proj-)?)[A-Za-z0-9_-]{24,}|AKIA[A-Z0-9]{16}|"
    rb"://[^\s/:]+:[^\s/@]+@|authorization:[ \t]*bearer[ \t]+[a-z\d._-]{14,}|"
    # Never consume newlines from ^: each blank line would rescan the whole run.
    rb'^[ \t]*["\']?(?:[\w.-]*[_-])?(?:password|passwd|api[_-]?key|secret|access[_-]?token|token)'
    # Allow one line break on either side of a structured colon only for quoted values.
    rb'["\']?[ \t]*(?:[:=][ \t]*["\']?|(?:\r?\n[ \t]*)?:[ \t]*(?:\r?\n[ \t]*)?["\'])'
    rb'(?!\$|\{|<|os\.|getenv|None\b|false\b|true\b)[^\s"\'{}()<>,;]{6,}'
)


def inspect_files(files):
    for name, (_, raw) in files.items():
        base = Path(name).name.casefold()
        check(
            not (
                base
                in {
                    ".env",
                    ".netrc",
                    "credentials.json",
                    "id_rsa",
                    "id_ed25519",
                    ".npmrc",
                }
                or base.startswith(".env.")
                and base != ".env.example"
                or base.endswith(
                    (".key", ".p12", ".pem", ".sqlite", ".sqlite3", ".db", ".mbox")
                )
                or CREDENTIAL_PATTERN.search(raw)
            ),
            "sensitive file or runtime data detected; stop for private review",
        )
        check(
            base not in {".gitattributes", ".gitmodules"}
            and not raw.startswith(b"version https://git-lfs.github.com/spec/"),
            "unsupported filters, LFS or submodules",
        )
        check(
            name == "SKILL.md" or base != "skill.md",
            "nested skill requires separate review",
        )


def history(p, tip):
    # Inspect objects reachable from this tip, including deleted content and messages.
    # No output contains the detected literal. Do not infer absence from a clean HEAD.
    entries = git(p, "rev-list", "--objects", tip).stdout.splitlines()
    check(len(entries) <= 20000, "history too large to audit here")
    ids = []
    for entry in entries:
        obj, _, path = entry.partition(b" ")
        if path:
            base = path.lower().split(b"/")[-1]
            check(
                base
                not in (
                    b".env",
                    b".netrc",
                    b"id_ed25519",
                    b"id_rsa",
                    b"credentials.json",
                ),
                "sensitive historical path",
            )
        ids.append(obj)
    data = b"\n".join(ids) + b"\n"
    index = git(p, "cat-file", "--batch-check", data=data).stdout.splitlines()
    check(
        len(index) == len(ids) and all(len(x.split()) == 3 for x in index),
        "incomplete object history",
    )
    check(
        sum(int(x.split()[2]) for x in index) < 4 * MAX_SIZE,
        "history too large to inspect automatically",
    )
    raw = git(p, "cat-file", "--batch", data=data).stdout
    check(
        not CREDENTIAL_PATTERN.search(raw),
        "sensitive historical content; quarantine source, review and rotate if needed",
    )


def links(files):
    fm, body = parsed_header(files)
    hermes = fm.get("metadata", {}).get("hermes", {})
    edges = {}
    for item in hermes.get("related_skills", fm.get("related_skills", [])) or []:
        if isinstance(item, str) and NAME.fullmatch(item):
            edges[item] = "related"
    for f, (_, data) in files.items():
        if f.endswith((".py", ".md", ".sh")):
            content = body if f == "SKILL.md" else data.decode(errors="ignore")
            if f.endswith(".md"):
                # Mask only path markers in the flag's same-line example argument.
                # Other paths and explicit instructions still count as dependencies.
                content = re.sub(
                    r"(?<![\w-])--(?:source|subdir)(?:[ \t]+|=)"
                    r"""(?:'[^'\r\n]*'|"[^"\r\n]*"|`[^`\r\n]*`|[^\s'"`;|&]+)""",
                    lambda arg: arg[0].replace("/skills/", " "),
                    content,
                )
            for hit in re.finditer(
                r"(?:skill_view\(\s*(?:name=)?['\"]|[Ll]oad `|/skills/(?:[a-z0-9_-]+/)?)([a-z0-9_-]+)(?:['\"`]|/)",
                content,
            ):
                if hit[1] != fm["name"] and NAME.fullmatch(hit[1]):
                    edges[hit[1]] = "inferred:" + f
    deps = fm.get("depends_on", hermes.get("depends_on", [])) or []
    check(isinstance(deps, list), "depends_on must be a list")
    for dep in deps:
        if isinstance(dep, str):
            dep = {"name": dep}
        check(isinstance(dep, dict), "malformed dependency")
        key = name_ok(dep.get("name"))
        kind = "required" if dep.get("required", True) else "optional"
        if dep.get("condition") or dep.get("when"):
            kind = "conditional"
        if dep.keys() - {"name", "required", "reason", "when", "condition"}:
            kind = "constraint-review"
        edges[key] = kind
    return edges


RISKS = {
    "absolute home": r"/(?:Users|home)/[^/\s]+/",
    "fixed Hermes path": r"~/.hermes/skills/",
    "mail identity": r"[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}",
    "credential selector": r'find-generic-password|[\'"]accounts[\'"]\]\[',
    "fixed account or host": r'(?i)\b(?:account|username|server|host|mailbox)\s*=\s*[\'"][a-z0-9_.@-]+[\'"]',
    "local endpoint": r"(?i)\blocalhost\b|\b(?:127\.|10\.|192\.168\.)\d+\.",
    "inline execution": r"!`[^`]+`",
}


def assess(files, n, work, row, personal=False):
    import tempfile

    from tools.skills_guard import scan_skill, should_allow_install

    inspect_files(files)
    fm, _ = parsed_header(files)
    check(fm["name"] == n, "merged name changed")
    row["links"] = links(files)
    issues = []
    for f, (_, data) in files.items():
        if f.endswith((".py", ".sh", ".md", ".yaml", ".json", ".toml", ".js", ".txt")):
            data = data.decode(errors="replace")
            for key, pattern in RISKS.items():
                hit = re.search(pattern, data)
                if hit:
                    issues.append(f"{f}:{1 + data[: hit.start()].count(chr(10))} {key}")
    row["findings"] = sorted(issues)[:30]
    row["portability"] = "ENVIRONMENT_BOUND" if issues else "NO_BINDING_DETECTED"
    required = [
        x
        for x in (
            "deps",
            "required_environment_variables",
            "required_credential_files",
            "prerequisites",
        )
        if fm.get(x)
    ]
    bindings = fm.get("metadata", {}).get("hermes", {}).get("config", [])
    if bindings:
        if isinstance(bindings, dict):
            bindings = [bindings]
        row["binding_keys"] = [b["key"] for b in bindings]
        required.append("skill settings")
    if required:
        row["setup_review"] = required
        if not issues:
            row["portability"] = "CONFIGURABLE"
    platforms = fm.get("platforms")
    if (
        platforms
        and {"darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform)
        not in platforms
    ):
        row["portability"] = "INCOMPATIBLE"
        raise Stop("platform incompatible; port or skip")
    if (
        len(
            {
                x.split(" ", 1)[-1]
                for x in issues
                if not x.startswith(("scripts/tests/", "tests/"))
            }
        )
        >= 3
    ):
        row["recommendation"] = (
            "DO_NOT_TRANSFER: review a separately named implementation"
        )
    with tempfile.TemporaryDirectory(dir=work) as d:
        root = Path(d) / n
        root.mkdir()
        e.materialize(root, files)
        result = scan_skill(
            root,
            source="personal-peer" if personal else "community",
            trust_level="trusted" if personal else "community",
        )
        row["scan_flags"] = sorted(
            {
                f"{x.file}:{x.line} {x.pattern_id}"
                for x in result.findings
                if x.severity in ("critical", "high")
            }
        )
        row["scan"] = result.verdict
        ok, _ = should_allow_install(result)
        check(ok is not False, "Hermes guard blocked candidate; review separately")


def receiver_guard(n, d, root, row):
    from agent.skill_utils import (
        get_all_skills_dirs,
        get_disabled_skill_names,
        get_project_skills_dirs,
        iter_skill_index_files,
    )
    from hermes_cli.config import load_config_readonly
    from tools.skill_usage import locked_skill_names

    check(n not in locked_skill_names(strict=True), "locked by user")
    check(
        not (load_config_readonly().get("skills", {}) or {}).get("write_approval"),
        "native write approval required; stop for owner",
    )
    disabled = get_disabled_skill_names()
    check(not ({n, row["path"]} & set(disabled)), "disabled; respect local policy")
    for base in [*get_all_skills_dirs(), *get_project_skills_dirs()]:
        if not base.exists():
            continue
        for md in iter_skill_index_files(base, "SKILL.md"):
            if md.parent.resolve() == d:
                continue
            if md.parent.name == n or re.search(
                r'(?m)^name:\s*[\'"]?' + re.escape(n) + r'[\'"]?\s*$',
                md.read_text(errors="replace"),
            ):
                raise Stop("external or project skill collision")
    manifest = root / ".bundled_manifest"
    if manifest.exists() and n in {
        s.partition(":")[0] for s in manifest.read_text().splitlines()
    }:
        row["owner"] = "bundled"
    hub = root / ".hub/lock.json"
    if hub.exists():
        data = json.loads(hub.read_text())["installed"]
        check(
            n not in data
            and all(item.get("install_path") != row["path"] for item in data.values()),
            "Hub-owned destination: resolve ownership first",
        )
    if "required_config" in row:
        check(
            binding_fingerprint(row["required_config"])
            == row.get("binding_fingerprint"),
            "local configuration changed; inspect again",
        )


CONTRACT = "references/portability.json"


def contract(files, name):
    if CONTRACT not in files:
        return {}
    rule = json.loads(files[CONTRACT][1])
    check(
        isinstance(rule, dict)
        and rule.get("schema_version") == 1
        and rule["skill"] == name
        and rule["portability"] in ("generalized", "adapted", "pseudo-portable")
        and type(rule["contract_revision"]) is int
        and rule["contract_revision"] > 0,
        "unsupported portability contract",
    )
    check("references/portability.md" in files, "missing portability rationale")
    for field in ("bindings", "migrations"):
        ids = set()
        for item in rule.get(field, []):
            key = item["id"]
            check(
                re.fullmatch(r"[a-zA-Z0-9._-]{1,80}", key) and key not in ids,
                "duplicate or invalid contract id",
            )
            ids.add(key)
            if field == "bindings":
                check(item.get("transfer") is False, "bindings must stay local")
    return rule


def binding_fingerprint(required):
    # Read only declared nonsecret selectors. Never expand environment references,
    # consult an adapter, or put resolved values in reports or journals.
    from hermes_cli.config import read_raw_config

    settings = (read_raw_config().get("skills") or {}).get("config", {})
    resolved = {}
    for binding, key in required.items():
        value = settings
        for part in key.split("."):
            value = value.get(part) if isinstance(value, dict) else None
        check(
            value is not None and str(value).strip(),
            "local configuration required: " + binding,
        )
        resolved[binding] = (key, value)
    return e.digest(json.dumps(resolved, sort_keys=True).encode())


def migration(before, after, row):
    if not before and not after:
        return
    check(
        after and after["contract_revision"] >= before.get("contract_revision", 0),
        "contract conflict: removed or rolled back",
    )
    check(
        before == after
        or before.get("contract_revision") != after["contract_revision"],
        "contract conflict: different rules at same revision",
    )
    old = {v["id"]: v for v in before.get("migrations", [])}
    new = {v["id"]: v for v in after.get("migrations", [])}
    check(
        all(new.get(k) == v for k, v in old.items()),
        "contract conflict: migration rewritten",
    )
    row.update(
        contract=after["contract_revision"],
        mode=after["portability"],
        migrations=[k for k in new if k not in old],
        local_bindings=[b["id"] for b in after.get("bindings", [])],
    )
    required = {
        b["id"]: b["key"]
        for b in after.get("bindings", [])
        if b.get("required", True) and b.get("source") == "hermes_config"
    }
    if required:
        row.update(
            required_config=required, binding_fingerprint=binding_fingerprint(required)
        )


def adapt(p, n, row, opt, already):
    from sources import LOCAL, SHARED

    choices = {}
    for arg in opt.adapt:
        key, sep, val = arg.partition("=")
        check(
            sep and val and name_ok(key) not in choices,
            "use --adapt name=/absolute/local.diff or name=native",
        )
        choices[key] = val
    adapted = row.get("mode") in ("adapted", "pseudo-portable")
    check(
        not (already or n in choices) or adapted,
        "contract conflict: adaptation needs an adapted contract",
    )
    if not adapted:
        return False
    shared = e.oid(p)
    row["shared_tree"] = text(p, "rev-parse", "HEAD^{tree}")
    before = e.tree_files(p, shared)
    if already:
        git(p, "checkout", "-q", LOCAL)
        e.integrate(p, shared)
    else:
        check(n in choices, "local adapter decision needed; use reviewed --adapt")
        check(not e.oid(p, "refs/heads/" + LOCAL), "reserved local branch occupied")
        git(p, "branch", SHARED.removeprefix("refs/heads/"), shared)
        git(p, "checkout", "-qb", LOCAL)
    diff = choices.get(n)
    if diff and diff != "native":
        path = Path(diff)
        check(
            path.is_absolute() and path.is_file() and not path.is_symlink(),
            "provide a reviewed absolute patch path",
        )
        raw = path.read_bytes()
        check(
            len(raw) <= MAX_SIZE and not CREDENTIAL_PATTERN.search(raw),
            "oversized or sensitive overlay",
        )
        row["adapter_patch"] = e.digest(raw)
        git(p, "apply", "--index", "--whitespace=error", "-", data=raw)
        inspect_files(e.inventory(p, False))
        e.save(p, "Apply reviewed receiver-only adaptation\n\nPull-Skill-Scope: local")
    after = e.tree_files(p, "HEAD")
    check(
        all(
            before.get(f) == after.get(f)
            for f in (CONTRACT, "references/portability.md")
        ),
        "contract conflict: private edits to shared rules",
    )
    git(p, "update-ref", "refs/pull-skill/approved-local", e.oid(p))
    return not already or bool(row.get("adapter_patch"))
