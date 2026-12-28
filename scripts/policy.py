"""Conservative checks, never secret extraction. A passing scan is NOT a trust decision."""

import json
import re
from itertools import pairwise
from pathlib import Path

import continuity
import engine as e
from engine import MAX_SIZE, Stop, check, git, text
from sources import NAME, name_ok, parsed_header

CREDENTIAL_PATTERN = re.compile(
    rb"(?im)-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----|"
    rb"(?:gh[pousr]_|sk-(?:proj-)?)[A-Za-z0-9_-]{24,}|AKIA[A-Z0-9]{16}|"
    rb"://[^\s/:]+:[^\s/@]+@|authorization:[ \t]*bearer[ \t]+[a-z\d._-]{14,}|"
    # Never consume newlines from ^: each blank line would rescan the whole run.
    rb'^[ \t]*(?:export[ \t]+)?["\']?(?:[\w.-]*[_-])?'
    rb"(?:password|passwd|api[_-]?key|secret|access[_-]?token|token)"
    # Allow one line break on either side of a structured colon only for quoted values.
    rb'["\']?[ \t]*(?:[:=][ \t]*["\']?|(?:\r?\n[ \t]*)?:[ \t]*(?:\r?\n[ \t]*)?["\'])'
    rb'(?!\$|\{|<|os\.|getenv|None\b|false\b|true\b)[^\s"\'{}()<>,;]{6,}'
)


def _binary_declarations(name, raw, files):
    # Only an exact existing package path and Git's built-in binary macro.
    # No patterns, user-defined macros, checkout conversion, filters or drivers.
    check(name == ".gitattributes" and len(raw) < 65536, "unsupported attribute file")
    for line in raw.split(b"\n"):
        if not line.strip(b" \t\r") or line.startswith(b"#"):
            continue
        hit = re.fullmatch(
            rb"([A-Za-z0-9_][A-Za-z0-9_./-]*)[ \t]+binary[ \t]*\r?", line
        )
        # A slashless basename would match at every directory depth.
        check(
            hit and b"/" in hit[1] and e.safe_path(hit[1].decode()) in files,
            "unsupported attribute: only literal packaged paths with a slash marked binary",
        )


# No publisher-provided exceptions. Only the receiver's existing private review
# record can establish an exact comparison, never a file in a skill directory.
def local_receipts():
    import os
    import stat

    from hermes_constants import get_hermes_home

    state = Path(get_hermes_home()) / "pull-skill"
    path = state / "reviewed.json"
    check(not state.is_symlink(), "linked review state")
    if not path.exists() and not path.is_symlink():
        return {}
    info = state.stat()
    check(
        info.st_uid == os.getuid() and not info.st_mode & 0o077,
        "private review state required",
    )
    check(not path.is_symlink() and path.is_file(), "invalid review file")
    with os.fdopen(
        os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
    ) as handle:
        info = os.fstat(handle.fileno())
        check(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and info.st_uid == os.getuid()
            and not info.st_mode & 0o077
            and info.st_size <= 32768,
            "private review file required",
        )
        data = json.loads(handle.read(32769))
    check(isinstance(data, list) and len(data) <= 64, "invalid baseline list")
    result = {}
    for entry in data:
        check(
            isinstance(entry, list)
            and len(entry) == 4
            and all(isinstance(part, str) for part in entry),
            "invalid receipt",
        )
        skill, rel, sha, kind = entry
        key = (name_ok(skill), e.safe_path(rel))
        check(
            key not in result
            and re.fullmatch("[a-f0-9]{64}", sha)
            and not sensitive_path(rel)
            and (
                (
                    kind == "embedded_private_key"
                    and rel.startswith("tests/")
                    and rel.endswith(".py")
                )
                or (
                    kind == "aws_access_key_leaked"
                    and "vendor" in Path(rel).parts
                    and rel.endswith(".js")
                )
            ),
            "unsupported review receipt",
        )
        result[key] = (sha, kind)
    return result


def reviewed(skill, baseline, proposed):
    if "SKILL.md" not in baseline or parsed_header(baseline)[0]["name"] != skill:
        return {}
    return {
        path: receipt
        for (n, path), receipt in local_receipts().items()
        if n == skill
        and path in baseline
        and proposed.get(path) == baseline[path]
        and not baseline[path][0]
        and e.digest(baseline[path][1]) == receipt[0]
    }


def _matches(approved, path, raw, executable=False):
    return bool(
        approved
        and not executable
        and path in approved
        and e.digest(raw) == approved[path][0]
    )


class Sensitive(Stop):
    """Do not include even the matching path in a public diagnostic."""


def sensitive_path(name):
    """Shared name check before either application publishes a file list."""
    base = Path(name).name.casefold()
    return (
        base
        in {
            ".env",
            ".envrc",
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
        or bool(CREDENTIAL_PATTERN.search(name.encode()))
    )


def inspect_files(files, approved=None):
    for name, (_, raw) in files.items():
        base = Path(name).name.casefold()
        if base == ".gitattributes":
            _binary_declarations(name, raw, files)
        if sensitive_path(name) or (
            CREDENTIAL_PATTERN.search(raw)
            and not _matches(approved, name, raw, files[name][0])
        ):
            raise Sensitive(
                "sensitive file or runtime data detected; stop for private review"
            )
        check(
            base != ".gitmodules"
            and not raw.startswith(b"version https://git-lfs.github.com/spec/"),
            "unsupported filters, LFS or submodules",
        )
        check(
            name == "SKILL.md" or base != "skill.md",
            "nested skill requires separate review",
        )


def _check_tree_names(tree, oid):
    # rev-list gives only one path per object. Each distinct tree, however,
    # records every immediate name, even for reused blobs and moved subtrees.
    # Entries are mode SP name NUL binary-oid, not line-delimited paths.
    check(len(oid) in (40, 64), "invalid history object ID")
    width = len(oid) // 2
    pos = 0
    while pos < len(tree):
        end = tree.find(b"\0", pos)
        space = tree.find(b" ", pos, end)
        check(
            pos < space < end - 1 and end + 1 + width <= len(tree),
            "invalid history tree",
        )
        if tree[space + 1 : end].lower() in (
            b".env",
            b".envrc",
            b".netrc",
            b"id_ed25519",
            b"id_rsa",
            b"credentials.json",
        ):
            raise Sensitive("sensitive historical path")
        pos = end + 1 + width


def history(p, tip, approved=None):
    # Inspect objects reachable from this tip, including deleted content and messages.
    # No output contains the detected literal. Do not infer absence from a clean HEAD.
    entries = git(p, "rev-list", "--objects", tip).stdout.splitlines()
    check(len(entries) <= 20000, "history too large to audit here")
    ids = []
    paths = []
    for entry in entries:
        obj, _, path = entry.partition(b" ")
        ids.append(obj)
        paths.append(path.decode(errors="replace"))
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
    # Scan each framed object separately. A match in one reviewed object cannot
    # suppress any other object, including an older/deleted version of that file.
    pos = 0
    for meta, path in zip(index, paths, strict=True):
        end = raw.index(b"\n", pos)
        check(raw[pos:end] == meta, "history object changed")
        oid, kind, size = meta.split()
        pos = end + 1 + int(size)
        content = raw[end + 1 : pos]
        pos += 1
        if kind == b"tree":
            _check_tree_names(content, oid)
        if CREDENTIAL_PATTERN.search(content) and not (
            kind == b"blob" and _matches(approved, path, content)
        ):
            raise Sensitive("sensitive historical content; review privately")
    check(pos == len(raw), "invalid history frame")


def links(files):
    fm, body = parsed_header(files)
    hermes = fm.get("metadata", {}).get("hermes", {})
    edges = {}
    for item in hermes.get("related_skills", fm.get("related_skills", [])) or []:
        if isinstance(item, str) and NAME.fullmatch(item):
            edges[item] = "related"
    for f, (_, data) in files.items():
        if f == continuity.NOTES:
            # Historical instructions describe past behavior, not present callers.
            continue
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
}


def inline_commands(data):
    """Line of the first nonempty bang-prefixed code span, not multiline prose."""
    for number, line in enumerate(data.splitlines(), 1):
        if "!" not in line:
            continue
        spans = line.split("`")
        if any(left.endswith("!") and body for left, body in pairwise(spans[:-1])):
            return number
    return None


def assess(files, n, work, row, personal=False, approved=None):
    import tempfile

    from tools.skills_guard import scan_skill, should_allow_install

    check(not approved or personal, "baseline review requires a trusted personal peer")
    inspect_files(files, approved)
    fm, _ = parsed_header(files)
    check(fm["name"] == n, "merged name changed")
    row["links"] = links(files)
    issues = []
    for f, (_, data) in files.items():
        if f.endswith((".py", ".sh", ".md", ".yaml", ".json", ".toml", ".js", ".txt")):
            data = data.decode(errors="replace")
            if line := inline_commands(data):
                issues.append(f"{f}:{line} inline execution")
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
    env = row["transfer"] = continuity.profile(files)
    env["receiver"] = continuity.HOST
    if env["declared"] and continuity.HOST not in env["declared"]:
        row["portability"] = "INCOMPATIBLE"
        raise Stop("platform incompatible; port or skip")
    import provision

    # An inventory of work, not a compatibility score. Never run a peer recipe.
    row["provision"] = provision.plan(files, env)
    needs = row["provision"]["needed"] or required or issues
    row["runtime"] = "SETUP_PENDING" if needs else "UNTESTED"
    if needs:
        row["recommendation"] = (
            "Check requirements; install approved missing components and configure the existing implementation. Test locally; report live checks separately."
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
        decision = result
        if approved:
            # Run the native scanner on the entire tree, keep its full verdict.
            # Use Hermes' own differential finding check, restricted to identical
            # reviewed artifacts and the single expected pattern per artifact.
            from collections import Counter

            from tools.skill_manager_scan import _finding_keys, _introduced_findings

            exact = {
                f: files[f]
                for f in approved
                if f in files and _matches(approved, f, files[f][1], files[f][0])
            }
            check(len(exact) == len(approved), "baseline receipt invalidated by merge")
            with tempfile.TemporaryDirectory(dir=work) as temp:
                prior = Path(temp) / n
                prior.mkdir()
                e.materialize(prior, exact)
                old = scan_skill(prior, source="personal-peer", trust_level="trusted")
                expected = [
                    f
                    for f in old.findings
                    if f.file in approved and f.pattern_id == approved[f.file][1]
                ]
                decision = _introduced_findings(
                    root, result, Counter(_finding_keys(prior, expected))
                )
            row["baseline_receipts"] = {f: list(pair) for f, pair in approved.items()}
            row["introduced_scan"] = decision.verdict
        ok, _ = should_allow_install(decision)
        check(ok is True, "Hermes guard blocked candidate; review separately")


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
            for f in (CONTRACT, "references/portability.md", continuity.NOTES)
        ),
        "contract conflict: private edits to shared rules",
    )
    git(p, "update-ref", "refs/pull-skill/approved-local", e.oid(p))
    return not already or bool(row.get("adapter_patch"))
