"""Inert, user-reviewed transfer history. Never surface arbitrary prose as instructions."""

import json
import re
import sys
from pathlib import PurePosixPath

import engine as e
from engine import check
from sources import NAME, parsed_header

NOTES = "references/transfer-notes.md"
HEADER = re.compile(
    rf"({NAME.pattern}) \| (rewrite|split|platform|intent) \| ({NAME.pattern}) \| ([0-9a-f]{{40}}|[0-9a-f]{{64}})"
)
FIELDS = (
    "Original",
    "Owner input",
    "Decision",
    "Differences",
    "Return",
    "macOS",
    "Linux",
    "Windows",
)


def decisions(files):
    """Keep the prose in the skill; only controlled identifiers and hashes in plans."""
    check(
        not any(p.casefold() == NOTES and p != NOTES for p in files),
        "ambiguous transfer notes path",
    )
    if NOTES not in files:
        return {}
    executable, raw = files[NOTES]
    check(
        not executable and len(raw) <= 65536 and b"\x00" not in raw,
        "unsafe transfer notes",
    )
    text = raw.decode("utf-8")
    # A non-LF boundary could hide a new heading inside the preceding field.
    check(
        not re.search(r"[\r\v\f\x1c-\x1e\x85\u2028\u2029]", text),
        "transfer notes require LF line endings",
    )
    parts = re.split(r"(?m)^## ", text)
    check(
        not parts[0].strip() and 1 < len(parts) <= 65,
        "invalid transfer notes; inspect privately",
    )
    entries = {}
    for block in parts[1:]:
        title, _, body = block.partition("\n")
        header = HEADER.fullmatch(title)
        check(
            header and header[1] not in entries,
            "invalid or duplicate transfer decision",
        )
        key, kind, source, rev = header.groups()
        if kind in ("split", "rewrite"):
            dest = parsed_header(files)[0]["name"]
            if source != dest:
                path = f"references/supersedes/{source}.json"
                if path not in files:
                    path = "references/origin.json"
                check(
                    path in files
                    and not files[path][0]
                    and len(files[path][1]) < 16384,
                    "missing discoverable prototype notice",
                )
                notice = json.loads(files[path][1])
                check(
                    isinstance(notice, dict)
                    and notice.get("schema") == 1
                    and notice.get("prototype") == source
                    and notice.get("replacement") == dest
                    and notice.get("revision") == rev,
                    "prototype notice and transfer decision disagree",
                )
        claims = {}
        for field in FIELDS:
            values = re.findall(rf"(?m)^{field}: ([^\n]*)$", body)
            check(
                len(values) == 1 and values[0].strip(),
                "missing or ambiguous transfer decision field: " + field,
            )
            if field in FIELDS[-3:]:
                status, sep, reason = values[0].partition(" - ")
                check(
                    sep
                    and reason.strip()
                    and status in ("tested", "partial", "untested", "unsupported"),
                    "invalid platform evidence",
                )
                claims[field.lower()] = status
        entries[key] = {
            "id": key,
            "kind": kind,
            "source": source,
            "revision": rev,
            "claims": claims,
            "digest": e.digest(block.rstrip("\n").encode()),
        }
    return entries


def retain(previous, incoming, result):
    """A clean Git merge/fast-forward may still erase a recorded decision."""
    for side in previous, incoming:
        check(
            all(result.get(k) == v for k, v in side.items()),
            "transfer decision removed or rewritten; preserve both and append a correction",
        )
    return sorted(result.keys() - previous.keys())


SYSTEMS = ("macos", "linux", "windows")
ALIASES = {"darwin": "macos", "win32": "windows"}
HOST = ALIASES.get(sys.platform, sys.platform)
# Indicators, not support claims. Disclosure is limited to one location per class.
SIGNALS = {
    key: re.compile(expr, re.IGNORECASE)
    for key, expr in {
        "macos": rb"\b(?:osascript|launchctl|xcrun|NSWorkspace|AppleScript|pbcopy|pbpaste|find-generic-password)\b|/Applications/|/opt/homebrew/",
        "linux": rb"\b(?:systemctl|xdotool|xvfb|wayland|apt-get)\b|/proc/(?:self|thread-self|[0-9]+)/|\.desktop\b",
        "windows": rb"\b(?:powershell|winreg|pywin32|win32com|cmd\.exe|LOCALAPPDATA)\b|[A-Z]:\\Program Files",
        "camoufox": rb"\bcamoufox\b",
        "playwright": rb"\bplaywright\b",
        "browser-profile": rb"user[_-]data[_-]dir|persistent_context|remote-debugging-port|connect_over_cdp",
        "interactive": rb"headless[ \t]*[=:][ \t]*false|\bheaded\b|\binteractive browser\b|\bDISPLAY=",
        "proxy": rb"\b(?:proxy|proxies|mitmproxy|socks5)\b",
        "external-project": rb"(?:~/[a-z0-9_-]+\b|Path\.home\(\)[ \t]*/[ \t]*[\"'])",
        "poppler": rb"\b(?:poppler|pdfinfo|pdftoppm)\b",
        "pypdf": rb"\bpypdf\b",
        "local-service": rb"\b(?:localhost|127\.0\.0\.1):[0-9]+",
        "interactive-auth": rb"\b(?:2fa|otp|two-factor|one-time code)\b",
        "native-code": rb"\b(?:ctypes|cffi|node-gyp|pkg-config)\b",
        "posix": rb"^#![^\n]{0,100}\b(?:bash|sh|zsh)\b|\b(?:fcntl|termios)\b",
    }.items()
}


def profile(files):
    fm = parsed_header(files)[0]
    declared = fm.get("platforms") or []
    if isinstance(declared, str):
        declared = [declared]
    check(
        isinstance(declared, list)
        and all(
            isinstance(k, str) and re.fullmatch("[A-Za-z0-9_-]{1,32}", k.strip())
            for k in declared
        ),
        "invalid platforms",
    )
    oses = {k.strip().lower() for k in declared}
    oses = {ALIASES.get(k, k) for k in oses}
    matrix = {
        os: (
            "unknown"
            if not oses
            else "declared_unverified"
            if os in oses
            else "excluded"
        )
        for os in SYSTEMS
    }
    signals = {}
    for path in sorted(files):
        f = PurePosixPath(path)
        if (
            path == NOTES
            or {"test", "tests", "vendor", "fixtures"}.intersection(f.parts)
            or f.name.startswith("test_")
        ):
            continue
        if f.name.lower() in (
            "pyproject.toml",
            "package.json",
            "cargo.toml",
            "pipfile",
            "environment.yml",
        ) or f.name.lower().startswith("requirements"):
            signals.setdefault("package-manifest", path)
        if f.suffix.lower() in (".dll", ".dylib", ".so", ".pyd", ".exe"):
            signals.setdefault("native-code", path)
        if f.suffix.lower() not in (
            ".md",
            ".py",
            ".sh",
            ".bash",
            ".command",
            ".ps1",
            ".js",
            ".ts",
            ".mjs",
            ".toml",
            ".yaml",
            ".yml",
            ".txt",
            ".json",
        ):
            continue
        raw = files[path][1]
        for k, pattern in SIGNALS.items():
            if k not in signals and (hit := pattern.search(raw)):
                signals[k] = f"{path}:{raw.count(bytes([10]), 0, hit.start()) + 1}"
    prereqs = sorted(
        k
        for k in (
            "deps",
            "required_commands",
            "required_environment_variables",
            "required_credential_files",
            "prerequisites",
            "requires_tools",
            "requires_toolsets",
        )
        if fm.get(k) or (fm.get("metadata", {}).get("hermes", {}) or {}).get(k)
    )
    # Count references, not dependencies. Never follow paths in peer prose.
    programs = set(
        re.findall(rb"\bwork/[A-Za-z0-9_.-]+\.(?:py|sh|js|ps1)\b", files["SKILL.md"][1])
    )
    missing = sum(path.decode() not in files for path in programs)
    if missing:
        signals["work-programs"] = "SKILL.md"
    entries = decisions(files)
    needs = bool(signals or prereqs or (oses and not set(SYSTEMS) <= oses))
    return {
        "matrix": matrix,
        "declared": sorted(oses),
        "signals": signals,
        "external_program_hints": missing,
        "setup_fields": prereqs,
        "decisions": list(entries.values()),
        "notes_needed": needs and not entries,
        "verification": "not run",
    }


def dependencies(graph, root):
    """Reach required, conditional and inferred edges even through identical nodes."""
    seen = {root}
    pending = [root]
    while pending:
        for child, kind in graph.get(pending.pop(), {}).items():
            if child not in seen and kind not in ("optional", "related"):
                seen.add(child)
                pending.append(child)
    return sorted(seen - {root})


# Ask only about the requested subtree. Never fetch library history or read an
# uncommitted descriptor as a substitute. Do not return paths of pending edits.
ENCLOSED = r"""
set -eu
export GIT_OPTIONAL_LOCKS=0 GIT_NO_LAZY_FETCH=1 GIT_NO_REPLACE_OBJECTS=1 GIT_TERMINAL_PROMPT=0 LC_ALL=C
cd -P "$1"
[ "$PWD" = "$1" ] && [ ! -e .git ] && [ ! -L .git ] || exit 22
g(){ git -c core.fsmonitor=false "$@"; }
root=$(g rev-parse --show-toplevel)
[ -d "$root/.git" ] && [ ! -L "$root/.git" ] && [ "$root" != "$PWD" ] || exit 23
if g config --includes --get-regexp '^(core\.(hookspath|worktree|sparsecheckout)|filter\.|extensions\.partialclone|remote\..*\.promisor)' >/dev/null; then exit 24; else test "$?" = 1; fi
if g show-ref --quiet --verify refs/heads/pull-skill/shared; then exit 25; else test "$?" = 1; fi
branch=$(g symbolic-ref -q HEAD)
[ "$branch" != refs/heads/pull-skill/local ] || exit 26
prefix=$(g rev-parse --show-prefix)
# grep matches individual lines. Refuse embedded newlines before checking scope.
case "$prefix" in *[[:cntrl:]]*) exit 29;; esac
printf '%s\n' "$prefix" | grep -Exq "$2" || exit 29
rev=$(g rev-parse --verify 'HEAD^{commit}')
entry=$(g ls-tree -l "$rev" -- SKILL.md)
set -- $entry
[ "$#" = 5 ] && [ "$1" = 100644 ] && [ "$2" = blob ] && [ "$4" -le 100000 ] && [ "$5" = SKILL.md ] || exit 27
obj=$3
status(){ g status --porcelain=v1 --no-renames --ignore-submodules=all --untracked-files=all -- .; }
s=$(status)
counts=$(printf '%s\n' "$s" | awk 'length { if(substr($0,1,2)=="??") u++; else { if(substr($0,1,1)!=" ") a++; if(substr($0,2,1)!=" ") b++ } } END { print 0+a,0+b,0+u }')
printf '%s\n%s\n%s\n' "$rev" "$prefix" "$counts"
g cat-file blob "$obj"
after=$(status)
[ "$s" = "$after" ] && [ "$rev" = "$(g rev-parse --verify HEAD)" ] && [ "$branch" = "$(g symbolic-ref -q HEAD)" ] || exit 28
"""


def diagnose(opt, work, root):
    import policy
    import sources as s

    check(
        opt.name
        and not opt.all
        and opt.ref == "HEAD"
        and not opt.subdir
        and not opt.review
        and not getattr(opt, "work_copy", False)
        and not getattr(opt, "extra", None),
        "use --diagnose-enclosing with one name and a working directory at HEAD only",
    )
    n = s.name_ok(opt.name)
    peer = s.Peer(opt, work, root)
    check(not peer.bundle and n in peer.items, "no named working directory")
    path = peer.root / peer.items[n]
    # name_ok restricts n to literal characters in both POSIX ERE and Python.
    prefix_pattern = rf"({NAME.pattern}/)?{n}/"
    data = s.shell(ENCLOSED, path, prefix_pattern, ssh=peer.ssh, max_bytes=102400)
    rev, prefix, counts, raw = data.split(b"\n", 3)
    check(
        re.fullmatch(rb"[a-f0-9]{40}(?:[a-f0-9]{24})?", rev)
        and re.fullmatch(rb"[0-9]{1,10} [0-9]{1,10} [0-9]{1,10}", counts),
        "invalid Git diagnosis",
    )
    check(
        re.fullmatch(prefix_pattern, prefix.decode()),
        "nonstandard enclosing subtree",
    )
    files = {"SKILL.md": (False, raw)}
    policy.inspect_files(files)
    fm, _ = parsed_header(files)
    check(fm["name"] == n, "enclosed identity mismatch")
    version = str(fm.get("version", ""))
    details = {
        "revision": rev.decode(),
        "subdir": prefix.decode()[:-1],
        "status": dict(
            zip(
                ("staged", "unstaged", "untracked"),
                map(int, counts.split()),
                strict=True,
            )
        ),
        "version": version
        if re.fullmatch(r"[0-9]+(?:\.[0-9]+){0,3}", version)
        else "unverified",
        "transfer": profile(files),
        "links": policy.links(files),
        "scope": "committed descriptor only; working changes counted, ignored files and external projects not assessed",
    }
    # A descriptor-only preview cannot establish absence of supplemental notes.
    details["transfer"]["notes_needed"] = None
    details["transfer"]["decisions"] = None
    return {
        "reason": "enclosing repository; do not assume the committed subtree matches this working copy",
        "enclosing": details,
    }


def document(p, name, files, *, known=None):
    """Create one deterministic documentation-only commit in private staging."""
    check(NOTES not in files, "transfer record exists; append manually")
    profile_data = profile(files)
    check(
        not known or profile_data["matrix"][known] != "excluded",
        "owner OS evidence contradicts declared platforms; verify before documenting",
    )
    signals = sorted(set(profile_data["signals"]) | set(profile_data["setup_fields"]))
    evidence = ", ".join(signals) or "no known markers; manual inventory still required"
    baseline = e.fingerprint(files)
    lines = [
        f"## platform-{baseline[:16]} | platform | {name} | {baseline}",
        "Original: Static inventory of the pre-documentation payload (SHA-256 content fingerprint); not a runtime test.",
        (
            "Owner input: Development and working platform (owner-reported): "
            + known
            + ". This records the source, not validation on the receiver."
            if known
            else "Owner input: No development OS or successful runtime test was supplied."
        ),
        f"Decision: Preserve behavior; check these possible dependencies individually: {evidence}.",
        "Differences: Documentation only. Do not move identities, browser profiles, trust stores, credentials or runtime data.",
        "Return: Check the existing implementation and provision its requirements first. Do not infer support on any other OS.",
    ]
    for system, risks in [
        (
            "macOS",
            "architecture, application paths, desktop permissions and local credential bindings",
        ),
        (
            "Linux",
            "distribution libraries, display/session access, sandbox and native packages",
        ),
        (
            "Windows",
            "native process launch, paths, permissions and shell or POSIX dependencies",
        ),
    ]:
        availability = profile_data["matrix"][system.lower()]
        if availability == "excluded":
            lines.append(
                f"{system}: unsupported - excluded by the current declaration; not tested here. Do not assume equivalent dependencies; check {risks}."
            )
        elif known == system.lower():
            lines.append(
                f"{system}: partial - source reported working; not verified by this transfer. Check {risks}."
            )
        else:
            lines.append(
                f"{system}: untested - declaration: {availability}; no working environment established. Verify {risks}."
            )
    if set(signals) & {
        "camoufox",
        "playwright",
        "interactive",
        "browser-profile",
        "proxy",
    }:
        lines.append(
            "On every OS verify the exact browser build, driver, interactive handoff, profile isolation, proxy and certificate policy on a safe fixture. A package import is not end-to-end evidence."
        )
    extra = {NOTES: (False, ("\n".join(lines) + "\n").encode())}
    expected = e.validate({**files, **extra})
    check(
        not (p / "references").is_symlink() and not (p / NOTES).exists(),
        "existing or linked transfer destination",
    )
    e.materialize(p, extra)
    e.git(p, "add", "--", NOTES)
    e.save(p, "Record static platform limitations for a future receiver")
    check(e.tree_files(p, "HEAD") == expected, "unexpected documentation commit")
    return expected
