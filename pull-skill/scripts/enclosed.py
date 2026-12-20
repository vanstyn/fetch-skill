"""A pinned skill in an ordinary enclosing checkout, never a parent Git fetch."""

import hashlib
import io
import re

import engine as e
import policy
import sources
import supplements
from engine import Stop, check

_OID = re.compile(r"[a-f0-9]{40}(?:[a-f0-9]{24})?")
_LIMIT = 2 * 1024 * 1024


def request(opt):
    """Validate nominations before contacting even a personal peer."""
    check(
        sources.name_ok(opt.name)
        and opt.personal_peer
        and not getattr(opt, "all", False)
        and not getattr(opt, "extra", None)
        and not opt.subdir
        and opt.ref == "HEAD"
        and _OID.fullmatch(opt.from_library),
        "--from-library requires a full personal-peer HEAD and one named skill",
    )
    names = list(getattr(opt, "working_file", ()) or ())
    check(
        all(n == "SKILL.md" or supplements._eligible(n) for n in names)
        and len(names) == len(set(names)),
        "unsafe or duplicate --working-file; use exact implementation files only",
    )
    e.validate(dict.fromkeys(names, (False, b"")))
    return names


# No status/diff (which can invoke filters), archive (export-ignore), checkout,
# fetch or peer-side interpreter. Check the physical scope on EVERY round trip.
_GUARD = r"""
set -eu
unset GIT_DIR GIT_WORK_TREE GIT_COMMON_DIR GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES GIT_CONFIG_COUNT GIT_CONFIG_PARAMETERS
export LC_ALL=C GIT_OPTIONAL_LOCKS=0 GIT_NO_REPLACE_OBJECTS=1 GIT_NO_LAZY_FETCH=1 GIT_ALLOW_PROTOCOL= GIT_TERMINAL_PROMPT=0
g(){ git -c core.fsmonitor=false -c core.untrackedCache=false -c core.ignoreCase=false -c submodule.recurse=false -c core.quotePath=true "$@"; }
cd -P "$1"
[ "$PWD" = "$1" ] && [ ! -e .git ] && [ ! -L .git ] || exit 20
rev=$2; pattern=$3; limit=$4; shift 4
root=$(g rev-parse --show-toplevel)
prefix=$(g rev-parse --show-prefix)
[ "$root/$prefix" = "$PWD/" ] && [ -d "$root/.git" ] && [ ! -L "$root/.git" ] || exit 21
case "$prefix" in *[[:cntrl:]]*) exit 21;; esac
printf '%s\n' "$prefix" | grep -Exq "$pattern" || exit 21
for d in .. "$root"; do
    [ ! -e "$d/SKILL.md" ] && [ ! -L "$d/SKILL.md" ] || exit 21
done
for f in shallow index.lock MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-apply rebase-merge BISECT_START sequencer objects/info/alternates info/grafts; do
    [ ! -e "$root/.git/$f" ] && [ ! -L "$root/.git/$f" ] || exit 22
done
if g config --includes --get-regexp '^(core\.(hookspath|worktree|sparsecheckout)|filter\.|include|extensions\.partialclone|remote\..*\.promisor)' >/dev/null; then exit 23; else test "$?" = 1; fi
branch=$(g symbolic-ref -q HEAD)
case "$branch" in refs/heads/pull-skill/*) exit 24;; refs/heads/*) :;; *) exit 24;; esac
reserved=$(g for-each-ref --format='%(refname)' refs/heads/pull-skill refs/pull-skill/approved-local)
head=$(g rev-parse --verify 'HEAD^{commit}')
[ -z "$reserved" ] && [ "$head" = "$rev" ] || exit 24
"""

_LIST = (
    _GUARD
    + r"""
# Pin the branch without returning its possibly private label.
branch_id=$(printf '%s' "$branch" | g hash-object --stdin)
printf '%s\0%s\0' "$prefix" "$branch_id"
g ls-tree -rlz "$rev" -- .
printf '\0'
g ls-files -svz -- .
printf '\0'
# With Git's path quoting, a name containing controls cannot impersonate two
# approved names. Do not transmit unapproved untracked paths, even as metadata.
others=$(g ls-files --others --exclude-standard -- .)
if [ -n "$others" ]; then
    printf '%s\n' "$others" | while IFS= read -r path; do
        for approved do
            if [ "$path" = "$approved" ]; then printf '%s\0' "$path"; continue 2; fi
        done
        exit 25
    done
fi
printf '\0'
"""
)

# Arguments are validated literal file names, never patterns. Check ancestors
# before find, and reject even a forced add matching an ignore rule.
_REGULAR = r"""
for path do
    d=.; tail=$path
    while [ "${tail#*/}" != "$tail" ]; do
        d=$d/${tail%%/*}; tail=${tail#*/}
        [ ! -L "$d" ] && [ -d "$d" ] || exit 26
        [ ! -e "$d/.git" ] && [ ! -L "$d/.git" ] || exit 26
        [ ! -e "$d/SKILL.md" ] && [ ! -L "$d/SKILL.md" ] || exit 26
        if [ -e "$d/HEAD" ] && [ -d "$d/objects" ]; then exit 26; fi
    done
done
bad=$(find "$@" -prune ! \( -type f -links 1 ! -perm -4000 ! -perm -2000 ! -perm -1000 -size "-$((limit+1))c" \) -print)
[ -z "$bad" ] || exit 27
if g check-ignore --no-index -- "$@" >/dev/null; then exit 28; else test "$?" = 1; fi
"""

_VERIFY = (
    _GUARD
    + "count=$1; shift\n"
    + _REGULAR
    + r"""
find "$@" -prune \( -perm -100 -o -perm -010 -o -perm -001 \) -print
printf '\0'
for path do
    [ "$count" -gt 0 ] || break
    wc -c < "$path"
    count=$((count-1))
done
printf '\0'
g hash-object --no-filters -- "$@"
"""
)

# Clean files are read by pinned object ID; only nominations come from disk.
# Do not send even the superseded descriptor blob or any archive metadata.
_READ = (
    _GUARD
    + 'ids=$1; shift\nif [ "$#" -gt 0 ]; then\n'
    + _REGULAR
    + r"""
    cat "$@"
fi
if [ -n "$ids" ]; then printf '%s\n' "$ids" | g cat-file --batch; fi
"""
)


def _run(peer, path, script, *args, limit=_LIMIT):
    # Stay under the single-argument limit of ssh's remote command as well.
    check(sum(len(arg) + 4 for arg in args) < 112000, "oversized library request")
    pattern = rf"({sources.NAME.pattern}/)?{peer.opt.name}/"
    return sources.shell(
        script,
        path,
        peer.opt.from_library,
        pattern,
        e.MAX_SIZE,
        *args,
        ssh=peer.ssh,
        max_bytes=limit,
    )


def _entries(records, index):
    entries = {}
    while raw := next(records):
        meta, name = raw.split("\t")
        e.safe_path(name)
        check(
            name in ("SKILL.md", ".gitignore", ".gitattributes")
            or name in supplements._CONTROL
            or supplements._eligible(name),
            "unsupported library file; review private, runtime or nested paths",
        )
        if index:
            flag, mode, oid, stage = meta.split()
            check(flag == "H" and stage == "0", "hidden or unmerged index entry")
            size = None
        else:
            mode, kind, oid, length = meta.split()
            check(kind == "blob" and length.isdecimal(), "missing or non-file blob")
            size = int(length)
        check(
            mode in ("100644", "100755")
            and _OID.fullmatch(oid)
            and name not in entries,
            "link, duplicate or invalid library entry",
        )
        entries[name] = (mode == "100755", oid, size)
    return entries


def _inspect(peer, path):
    selected = request(peer.opt)
    raw = _run(peer, path, _LIST, *selected)
    try:
        records = iter(raw.decode().split("\0"))
        prefix, branch_id = next(records), next(records)
        check(
            re.fullmatch(rf"({sources.NAME.pattern}/)?{peer.opt.name}/", prefix)
            and _OID.fullmatch(branch_id),
            "invalid library scope",
        )
        tree = _entries(records, False)
        index = _entries(records, True)
        *others, end, trailer = records
        check(
            not end
            and not trailer
            and "SKILL.md" in tree
            and tree.keys() == index.keys()
            and len(others) == len(set(others))
            and not tree.keys() & set(others)
            and set(others) <= set(selected) <= tree.keys() | set(others),
            "missing, ignored, added, deleted or unapproved library path",
        )
        clean = sorted(tree.keys() - set(selected))
        names = selected + clean
        e.validate(dict.fromkeys(names, (False, b"")))
        check(sum(tree[n][2] for n in clean) <= e.MAX_SIZE, "oversized library skill")
        stamp = _run(peer, path, _VERIFY, str(len(selected)), *names)
        modes, lengths, hashes = stamp.decode().split("\0")
        executable = set(modes.splitlines())
        sizes = [int(x) for x in lengths.splitlines()] + [tree[n][2] for n in clean]
        check(
            executable <= set(names) and min(sizes) >= 0 and sum(sizes) <= e.MAX_SIZE,
            "invalid or oversized library skill",
        )
        entries = {}
        for n, oid, size in zip(names, hashes.splitlines(), sizes, strict=True):
            current = (n in executable, oid, size)
            check(_OID.fullmatch(oid), "invalid working file hash")
            if n in tree:
                check(
                    (tree[n] != current) == (n in selected),
                    "--working-file must match every changed file and no clean file",
                )
                check(index[n][:2] in (tree[n][:2], current[:2]), "partial staging")
            entries[n] = current
    except (StopIteration, ValueError) as exc:
        raise Stop("invalid or incomplete library inventory") from exc
    return {
        "revision": peer.opt.from_library,
        "subdir": prefix[:-1],
        "working_files": selected,
        "fingerprint": e.digest(raw + stamp + b"\0" + "\0".join(selected).encode()),
    }, entries


def acquire(peer, name, path):
    evidence, entries = _inspect(peer, path)
    selected = evidence["working_files"]
    ids = "\n".join(oid for n, (_, oid, _) in entries.items() if n not in selected)
    data = io.BytesIO(
        _run(peer, path, _READ, ids, *selected, limit=e.MAX_SIZE + 96 * len(entries))
    )
    files = {}
    for n, (mode, oid, size) in entries.items():
        if n not in selected:
            check(
                data.readline(96) == f"{oid} blob {size}\n".encode(),
                "missing library blob",
            )
        raw = data.read(size)
        h = hashlib.new("sha1" if len(oid) == 40 else "sha256", usedforsecurity=False)
        h.update(f"blob {size}\0".encode())
        h.update(raw)
        check(len(raw) == size and h.hexdigest() == oid, "library content changed")
        if n not in selected:
            check(data.read(1) == b"\n", "truncated library blob")
        else:
            try:
                text = raw.decode()
            except UnicodeError:
                raise Stop("use UTF-8 implementation text for --working-file") from None
            check(
                not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]", text),
                "use UTF-8 implementation text for --working-file",
            )
        files[n] = (mode, raw)
    check(not data.read(1), "unexpected library content")
    policy.inspect_files(e.validate(files))
    check(sources.parsed_header(files)[0]["name"] == name, "library identity mismatch")
    check(_inspect(peer, path)[0] == evidence, "library changed during transfer")
    peer.enclosed[name] = evidence
    peer.pins[name] = (
        path,
        (evidence["revision"], "enclosed", evidence["fingerprint"]),
        e.fingerprint(files),
    )
    why = (
        f"enclosing Git library {evidence['revision']}:{evidence['subdir']} via {peer.transport}; "
        f"reviewed working files: {', '.join(selected) or 'none'}; "
        "no standalone history: skill is a subtree, library history not transferred"
    )
    return None, files, why


def recheck(peer, name):
    path, info, _ = peer.pins[name]
    check(
        path == peer.root / peer.items[name]
        and peer.opt.name == name
        and peer.opt.from_library == info[0]
        and _inspect(peer, path)[0]["fingerprint"] == info[2],
        "library changed before publication",
    )
