"""Read-only, individually nominated additions to a skill's Git HEAD."""

import json
import re
import tarfile

import engine as e
import policy
from engine import Stop, check
from sources import name_ok, shell

_COMPONENT = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+ -]{0,254}")
_MANIFEST = "references/supplements.json"
_CONTROL = {
    _MANIFEST,
    policy.CONTRACT,
    "references/portability.md",
    "references/transfer-notes.md",
    "references/origin.json",
    "references/consolidation.json",
}


# Omit these names from reports, not just from the transfer allowlist. This is a
# conservative screen, not proof that a file is public or safe to distribute.
_PRIVATE = re.compile(
    r"credential|secret|password|passwd|token|api[-_ ]?key|private[-_ ]?key|"
    r"(?:^|[^a-z0-9])(?:"
    r"auth|oauth2?|accounts?|cookies?|keychain|keyring|keys?|private|netrc|"
    r"id_(?:rsa|ed25519|dsa|ecdsa)|ssh|gpg|p12|pfx|pem|crt|jks|kdbx|"
    r"runtime|state|sessions?|logs?|captures?|recordings?|screenshots?|history|"
    r"profiles?|config\.ya?ml|traces?|dumps?|jsonl|sql|bin$|downloads?|backups?|"
    r"mailbox|mbox|eml|har|pcap(?:ng)?|sqlite3?|db|pid|"
    r"__pycache__|cache|node_modules|venv|tmp|py[co]|zip|tar|tgz|gz|xz|bz2|"
    r"so|dylib|exe|dll|skill\.md)(?:[^a-z0-9]|$)",
    re.IGNORECASE,
)


def _eligible(path):
    folded = path.casefold()
    return (
        0 < len(path) < 1024
        and path.isascii()
        and not {"env", "dotenv", "environment"}.intersection(
            re.split("[^a-z0-9]+", folded)
        )
        and folded not in _CONTROL
        and not (
            folded.startswith("references/supersedes/") and folded.endswith(".json")
        )
        and not _PRIVATE.search(path)
        and not policy.CREDENTIAL_PATTERN.search(path.encode())
        and all(
            _COMPONENT.fullmatch(part) and not part.endswith((".", " "))
            for part in path.split("/")
        )
    )


def check_requirements(files, row, inherited=()):
    """Check committed files, retaining shared requirements across adaptation."""
    required = set(inherited)
    if _MANIFEST in files:
        manifest = json.loads(files[_MANIFEST][1])
        check(
            isinstance(manifest, dict)
            and manifest.get("schema") == 1
            and isinstance(manifest.get("required"), list)
            and all(
                isinstance(x, str) and e.safe_path(x) for x in manifest["required"]
            ),
            "invalid supplemental requirements",
        )
        required.update(manifest["required"])
    if required or _MANIFEST in files:
        row["required_files"] = sorted(x for x in required if _eligible(x))
        check(
            required <= files.keys(),
            "required supplemental files missing; review privately before --extra",
        )
    return required


def parse(values):
    """Validate literal --extra arguments; never infer paths from incoming files."""
    grouped = {}
    for value in values:
        check(isinstance(value, str), "use --extra NAME:relative/path")
        name, sep, path = value.partition(":")
        check(sep and _eligible(path), "unsafe --extra; use NAME:relative/path")
        paths = grouped.setdefault(name_ok(name), {})
        check(path not in paths, "duplicate --extra path")
        paths[path] = (False, b"")
    return {name: sorted(e.validate(paths)) for name, paths in grouped.items()}


_LIST = r"""
set -eu
export GIT_OPTIONAL_LOCKS=0 GIT_NO_REPLACE_OBJECTS=1 GIT_TERMINAL_PROMPT=0 LC_ALL=C
cd -P "$1"
[ "$PWD" = "$1" ] && [ ! -L .git ] || exit 20
[ -e .git ] || exit 0
[ -d .git ] || exit 21
shift
g(){ git -c core.fsmonitor=false "$@"; }
[ "$(g rev-parse --show-toplevel)" = "$PWD" ] || exit 22
g ls-files -z --others --exclude-standard -- "$@"
printf '\0'
g ls-files -z --others --ignored --exclude-standard -- "$@"
"""
_EXCLUDES = [
    ":(exclude,glob)**/" + item + suffix
    for item in sorted(e.CACHE | {"node_modules", ".cache", ".venv"})
    for suffix in ("", "/**")
]


def metadata(peer, name):
    """Also pin withheld names privately, so obscuring them cannot hide changes."""
    if getattr(peer, "bundle", None):
        return {}, None
    root = peer.root / peer.items[name]
    data = shell(_LIST, root, *_EXCLUDES, ssh=peer.ssh, max_bytes=2 * 1024 * 1024)
    if not data:
        return {}, None
    check(data.endswith(b"\0"), "incomplete supplementary inventory")
    check(data.count(b"\0") <= 2001, "oversized supplementary inventory")
    names = data[:-1].split(b"\0")
    check(
        b"" in names and len(set(names)) == len(names),
        "invalid or ambiguous supplementary inventory",
    )
    split = names.index(b"")
    result = {}
    for group, batch in (("untracked", names[:split]), ("ignored", names[split + 1 :])):
        paths = [raw.decode(errors="replace") for raw in batch]
        result[group] = sorted(p for p in paths if _eligible(p))
    return result, e.digest(data)


def inventory(peer, name):
    """Report safe names only; no working-file reads, including for ignored paths."""
    return metadata(peer, name)[0]


_READ = r"""
set -eu
unset TAR_OPTIONS
export COPYFILE_DISABLE=1 LC_ALL=C
cd -P "$1"
[ "$PWD" = "$1" ] && [ -d .git ] && [ ! -L .git ] || exit 20
left=$2
shift 2
for file do
    dir=.
    tail=$file
    while [ "${tail#*/}" != "$tail" ]; do
        dir=$dir/${tail%%/*}
        tail=${tail#*/}
        [ ! -L "$dir" ] && [ -d "$dir" ] || exit 21
        [ ! -e "$dir/.git" ] && [ ! -L "$dir/.git" ] || exit 21
        [ ! -e "$dir/SKILL.md" ] && [ ! -L "$dir/SKILL.md" ] || exit 21
        if [ -e "$dir/HEAD" ] && [ -d "$dir/objects" ]; then exit 21; fi
    done
    # tar alone cannot detect a hardlink when only one name was requested.
    [ "$(find "$file" -prune -type f -links 1 ! -perm -4000 ! -perm -2000 \
        ! -perm -1000 -size "-$((left+1))c" -print)" = "$file" ] || exit 22
    size=$(wc -c < "$file")
    [ "$size" -le "$left" ] || exit 23
    left=$((left-size))
done
exec tar --format=ustar --no-recursion -cf - -- "$@"
"""


def _unpack(data, paths):
    # Decode just the expected ordinary ustar records. No extraction to disk,
    # decompression, PAX overrides, GNU long names or following links.
    result = {}
    stamps = []
    offset = 0
    total = 0
    for path in paths:
        try:
            entry = tarfile.TarInfo.frombuf(
                data[offset : offset + 512], "utf-8", "strict"
            )
        except (tarfile.TarError, ValueError) as exc:
            raise Stop("invalid supplementary archive") from exc
        total += entry.size
        check(
            entry.name == path
            and path not in result
            and not entry.linkname
            and 0 <= entry.mode <= 0o777
            and entry.type in (tarfile.REGTYPE, tarfile.AREGTYPE)
            and 0 <= entry.size
            and total <= e.MAX_SIZE,
            "unexpected or oversized supplementary file",
        )
        offset += 512
        raw = data[offset : offset + entry.size]
        result[path] = (bool(entry.mode & 0o111), raw)
        stamps.append((path, entry.mode, e.digest(raw)))
        offset += (entry.size + 511) // 512 * 512
    check(
        len(data) % 512 == 0 and len(data) >= offset + 1024 and not any(data[offset:]),
        "unexpected or missing supplementary entries",
    )
    return e.validate(result), tuple(stamps)


def payload(peer, name, selected):
    """Read only the already nominated, inventoried paths, in order."""
    root = peer.root / peer.items[name]
    check(
        selected
        and len(set(selected)) == len(selected)
        and all(_eligible(p) for p in selected),
        "unsafe or duplicate supplementary path",
    )
    data = shell(
        _READ,
        root,
        e.MAX_SIZE,
        *selected,
        ssh=peer.ssh,
        max_bytes=e.MAX_SIZE + 1024 * len(selected) + 65536,
    )
    files, stamps = _unpack(data, selected)
    for _, raw in files.values():
        try:
            text = raw.decode("utf-8")
        except UnicodeError:
            raise Stop("binary supplemental file; use reviewed UTF-8 text") from None
        check(
            not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", text),
            "binary supplemental file; use reviewed UTF-8 text",
        )
    policy.inspect_files(files)
    return files, stamps
