"""Catalog and read-only transports. No source hooks, config or working data are copied with Git."""

import io
import re
import shlex
import tarfile
import urllib.parse
from pathlib import Path

import engine as e
import yaml
from engine import Stop, check, command, digest, fetch, fingerprint, inventory

NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
SHARED = "refs/heads/pull-skill/shared"
LOCAL = "pull-skill/local"


def name_ok(name):
    check(
        NAME.fullmatch(name or ""),
        "invalid skill identifier; use exact lowercase directory name",
    )
    return name


def register(table, path):
    parts = path.split("/")
    check(1 <= len(parts) <= 2, "only flat and category/name roots supported")
    for part in parts:
        name_ok(part)
    name = parts[-1]
    check(name not in table, "ambiguous or duplicate skill: " + name)
    table[name] = path


def catalog(root):
    result = {}
    if not root.exists():
        return result
    for item in sorted(root.iterdir()):
        if item.name.startswith(".") or not item.is_dir():
            continue
        if (item / "SKILL.md").is_file():
            register(result, item.name)
        else:
            for sub in sorted(item.iterdir()):
                if not sub.name.startswith(".") and (sub / "SKILL.md").is_file():
                    register(result, item.name + "/" + sub.name)
    return result


# Same POSIX probe on both platforms. NEVER interpret a failed Git command as a plain directory.
PROBE = r"""
set -eu
export GIT_OPTIONAL_LOCKS=0 GIT_NO_REPLACE_OBJECTS=1 GIT_TERMINAL_PROMPT=0 LC_ALL=C
g(){ git -c core.fsmonitor=false "$@"; }
cd -P "$1"
test -f SKILL.md && test ! -L SKILL.md || exit 20
if [ ! -e .git ] && [ ! -L .git ]; then
    d=$PWD
    while [ "$d" != / ]; do
        if [ -e "$d/.git" ] || [ -L "$d/.git" ]; then echo enclosing; exit; fi
        d=$(dirname "$d")
    done
    echo plain; exit
fi
[ -d .git ] && [ ! -L .git ] || { echo worktree; exit; }
[ "$(g rev-parse --show-toplevel)" = "$PWD" ] || exit 21
for f in shallow index.lock MERGE_HEAD CHERRY_PICK_HEAD REVERT_HEAD rebase-apply rebase-merge BISECT_START sequencer objects/info/alternates info/grafts; do
    [ ! -e .git/"$f" ] || { echo incomplete; exit; }
done
if g config --includes --get core.hooksPath >/dev/null; then
    echo hooks; exit
else
    [ "$?" -eq 1 ] || exit 21
fi
if g config --local --get-regexp '^remote\..*\.uploadpack' >/dev/null; then echo special; exit; fi
if g config --local --get-regexp '^(filter\.|core\.(worktree|sparsecheckout)|include|extensions\.partialclone|remote\..*\.promisor|merge\..*\.driver)' >/dev/null; then echo special; exit; fi
flags=$(g ls-files -v)
if printf '%s\n' "$flags" | grep -q '^[a-zS] '; then echo special; exit; fi
st=$(g status --porcelain=v1 --untracked-files=all --ignore-submodules=none)
[ -z "$st" ] || { echo dirty; exit; }
branch=$(g symbolic-ref -q HEAD) || { echo detached; exit; }
head=$(g rev-parse --verify HEAD)
if g show-ref --verify --quiet refs/heads/pull-skill/shared; then
    tip=$(g rev-parse refs/heads/pull-skill/shared)
    [ "$branch" = refs/heads/pull-skill/local ] || { echo wrongbranch; exit; }
    g merge-base --is-ancestor "$tip" "$head" || { echo unpromoted; exit; }
    approved=$(g rev-parse --verify refs/pull-skill/approved-local 2>/dev/null || :)
    [ "$approved" = "$head" ] || { echo unpromoted; exit; }
    printf 'git %s %s %s\n' "$head" refs/heads/pull-skill/shared "$tip"
else
    [ "$branch" != refs/heads/pull-skill/local ] || { echo wrongbranch; exit; }
    printf 'git %s HEAD %s\n' "$head" "$head"
fi
"""


def shell(script, *args, ssh=()):
    cmd = ["sh", "-s", "--", *map(str, args)]
    if ssh:
        cmd = [*ssh, shlex.join(cmd)]
    import os

    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_") or k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")
    }
    return command(
        cmd,
        env=env,
        data=script.encode(),
        label="SSH inspection" if ssh else "checkout inspection",
    ).stdout


def probe(path, ssh=(), allow_dirty=False):
    words = shell(PROBE, path, ssh=ssh).decode().strip().split()
    if words == ["plain"]:
        return ("plain", "", "")
    if words == ["dirty"] and allow_dirty:
        return ("dirty", "", "")
    if len(words) != 4 or words[0] != "git":
        reason = {
            "dirty": "uncommitted staged, unstaged or untracked changes; review on owning agent",
            "enclosing": "enclosing repository; select a committed subtree",
            "hooks": "configured core.hooksPath; review manually",
            "special": "unsupported Git configuration or hidden index changes",
            "unpromoted": "UNPROMOTED_CHANGES: review local branch on owning agent",
            "incomplete": "unfinished operation or incomplete history",
            "detached": "detached HEAD; select a local branch",
        }.get(
            words[0] if words else "", "unsupported worktree, branch or invalid probe"
        )
        raise Stop(reason)
    return tuple(words[1:])


SSH = [
    "ssh",
    "-oBatchMode=yes",
    "-oStrictHostKeyChecking=yes",
    "-oForwardAgent=no",
    "-oClearAllForwardings=yes",
    "-oConnectTimeout=12",
    "-oRequestTTY=no",
]
LIST = r"""
set -eu
case "$1" in '~/'*) base="$HOME/${1#??}";; /*) base=$1;; *) exit 22;; esac
cd -P "$base"
if [ -f SKILL.md ]; then
    printf '%s\0%s\0%s\0' single "$(dirname "$PWD")" "${PWD##*/}"; exit
fi
if [ "$2" = home ]; then cd -P skills; fi
printf '%s\0%s\0' library "$PWD"
for f in */SKILL.md */*/SKILL.md; do
    [ -f "$f" ] || continue
    d=${f%/SKILL.md}
    [ ! -L "$d" ] && [ ! -L "${d%%/*}" ] || exit 23
    case "$d" in */*) if [ -f "${d%%/*}/SKILL.md" ]; then continue; fi;; esac
    printf '%s\0' "$d"
done
"""


def snapshot_ssh(peer, path):
    data = shell(
        'set -eu; cd -P "$1"; COPYFILE_DISABLE=1 tar -cf - .', path, ssh=peer.ssh
    )
    check(len(data) < 2 * e.MAX_SIZE, "large SSH archive; inspect manually")
    result = {}
    size = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
            for f in tar:
                if f.name in (".", "./") and f.isdir():
                    continue
                name = e.safe_path(f.name.removeprefix("./"))
                if f.isdir() or any(x in e.CACHE for x in name.split("/")):
                    continue
                size += f.size
                check(
                    f.isfile()
                    and not f.issparse()
                    and name not in result
                    and size <= e.MAX_SIZE,
                    "special link, duplicate, sparse file or oversized directory",
                )
                result[name] = (bool(f.mode & 0o111), tar.extractfile(f).read())
    except tarfile.TarError as exc:
        raise Stop("incomplete archive") from exc
    return e.validate(result)


def parsed_header(files):
    check("SKILL.md" in files, "missing SKILL.md")
    raw = files["SKILL.md"][1].decode("utf-8-sig")
    match = re.match(r"^---\s*\n(.*?)\n---[ \t]*\r?(?:\n|$)", raw, re.DOTALL)
    check(match and len(raw) < 100001, "invalid or oversized SKILL.md")
    try:
        header = match.group(1)
        check(
            len(header) < 24576
            and not any(
                isinstance(x, (yaml.tokens.AliasToken, yaml.tokens.AnchorToken))
                for x in yaml.scan(header)
            ),
            "unsupported YAML aliases",
        )
        fm = yaml.safe_load(header)
    except yaml.YAMLError as exc:
        raise Stop("invalid YAML") from exc
    check(
        isinstance(fm, dict)
        and isinstance(fm.get("description"), str)
        and fm["description"].strip()
        and isinstance(fm.get("name"), str),
        "missing skill metadata",
    )
    name_ok(fm["name"])
    return fm, raw[match.end() :]


def _catalog_blobs(repo, rev, sub, path, limit):
    # Scope the tree to the exact skill, not a user-supplied Git pathspec.
    tree = rev + (":" + sub if sub else "")
    entries = e.git(repo, "ls-tree", "-rlz", tree, "--", path).stdout
    for entry in entries.split(b"\0"):
        if not entry:
            continue
        meta, raw = entry.split(b"\t", 1)
        mode, kind, obj, size = meta.split()
        if kind == b"blob" and mode in (b"100644", b"100755") and int(size) < limit:
            yield raw.decode(errors="replace"), obj.decode()


class Peer:
    def __init__(self, opt, work, root):
        self.opt, self.work, self.ssh, self.items = opt, work, [], {}
        self.sshcmd = SSH[:]
        self.single = False
        self.bundle = None
        self.pins = {}
        src = opt.source or ""
        direct = (
            re.fullmatch(r"([\w.@-]+):(/.*|~/.*)", src) if "://" not in src else None
        )
        if opt.host or direct:
            self.transport = "ssh"
            host = opt.host if opt.host else direct[1]
            if opt.user:
                check("@" not in host, "specify user once")
                host = opt.user + "@" + host
            check(
                re.fullmatch(
                    r"(?:[A-Za-z0-9_][\w.-]*@)?[A-Za-z0-9_][A-Za-z0-9._-]*", host
                ),
                "invalid SSH host",
            )
            if opt.port is not None:
                check(0 < opt.port < 65536, "invalid SSH port")
                self.sshcmd.extend(["-p", str(opt.port)])
            self.host = host
            self.ssh = self.sshcmd + [host]
            base = opt.hermes_home if opt.host else direct[2]
            found = (
                shell(LIST, base, "home" if opt.host else "path", ssh=self.ssh)
                .decode()
                .split("\0")
            )
            # A library with one entry has broader scope than a direct skill path.
            check(
                len(found) >= 3
                and found[-1] == ""
                and found[0] in ("single", "library")
                and Path(found[1]).is_absolute()
                and found[1].isprintable(),
                "invalid SSH catalog",
            )
            self.root = Path(found[1])
            self.single = found[0] == "single"
            if self.single:
                check(len(found) == 4 and "/" not in found[2], "invalid SSH skill")
            for entry in found[2:-1]:
                register(self.items, entry)
            src = host + ":" + str(self.root) + ":" + str(opt.port)
        elif (
            "://" in src
            or re.match(r"^[\w.-]+@[\w.-]+:", src)
            or opt.subdir
            or (Path(src).expanduser() / "HEAD").is_file()
            and (Path(src).expanduser() / "objects").is_dir()
        ):
            self.transport = "git-only"
            if "://" in src:
                u = urllib.parse.urlsplit(src)
                check(
                    u.scheme in ("file", "ssh", "https", "http")
                    and (u.scheme != "http" or opt.allow_http),
                    "use HTTPS; plain HTTP requires --allow-http",
                )
                check(
                    not u.password
                    and not u.query
                    and not u.fragment
                    and (not u.username or u.scheme == "ssh")
                    and src.isprintable(),
                    "do not embed credentials in URLs",
                )
                if u.scheme == "file":
                    check(
                        u.netloc in ("", "localhost") and u.path.startswith("/"),
                        "invalid file URL",
                    )
            elif "@" not in src:
                src = str(Path(src).expanduser().resolve(strict=True))
            check(not src.startswith("-") and "::" not in src, "invalid Git endpoint")
            self.repo = work / ".upstream"
            e.init(self.repo)
            shared = e.text(
                self.repo, "ls-remote", "--refs", "--", src, SHARED, ssh=self.sshcmd
            )
            if shared:
                check(
                    opt.ref in ("HEAD", SHARED),
                    "explicit local or unclassified ref on adapted repository",
                )
            self.rev = fetch(
                self.repo,
                src,
                SHARED if shared else opt.ref,
                shared.split()[0] if shared else None,
                ssh=self.sshcmd,
            )
            e.git(self.repo, "update-ref", "refs/heads/main", self.rev)
            self.bundle = src
            sub = e.safe_path(opt.subdir.strip("/")) if opt.subdir else ""
            names = e.git(
                self.repo, "ls-tree", "-r", "--name-only", "-z", self.rev
            ).stdout.split(b"\0")
            self.subs = {}
            if sub or b"SKILL.md" in names:
                # Discovery needs only the descriptor. Validate the full tree on acquisition.
                files = {
                    path: (False, e.git(self.repo, "cat-file", "blob", obj).stdout)
                    for path, obj in _catalog_blobs(
                        self.repo, self.rev, sub, "SKILL.md", e.MAX_SIZE
                    )
                    if path == "SKILL.md"
                }
                name = parsed_header(files)[0]["name"]
                self.items[name] = name
                self.subs[name] = sub
            else:
                for raw in names:
                    if not raw.endswith(b"/SKILL.md"):
                        continue
                    path = e.safe_path(raw.decode().rsplit("/", 1)[0])
                    rel = path.removeprefix("skills/")
                    if any(x.startswith(".") for x in path.split("/")):
                        continue
                    register(self.items, rel)
                    self.subs[rel.split("/")[-1]] = path
            src += f"#{sub}"
        else:
            self.transport = "local"
            self.root = Path(src).expanduser().resolve(strict=True)
            if (self.root / "SKILL.md").is_file():
                self.single = True
                self.items = {name_ok(self.root.name): self.root.name}
                self.root = self.root.parent
            else:
                if (self.root / "skills").is_dir() and not (
                    self.root / "skills/SKILL.md"
                ).exists():
                    self.root /= "skills"
                self.items = catalog(self.root)
            check(self.root != root, "source and target coincide")
            src = str(self.root)
        check(self.items, "no source skills found")
        self.key = digest(src.encode())

    def acquire(self, name, p):
        rel = self.items[name]
        if self.bundle:
            sub = self.subs[name]
            if sub:
                return (
                    None,
                    e.tree_files(self.repo, self.rev + ":" + sub),
                    "committed subtree " + sub + " at " + self.rev,
                )
            return fetch(p, str(self.repo), self.rev, self.rev), None, ""
        path = self.root / rel
        if not self.ssh:
            check(path.resolve() == path, "linked source directory")
        info = probe(path, self.ssh)
        if info[0] == "plain":
            check(self.opt.ref == "HEAD", "plain directory has no ref")

            def grab():
                return snapshot_ssh(self, path) if self.ssh else inventory(path)

            files = grab()
            check(fingerprint(files) == fingerprint(grab()), "source changed")
            tip = None
        else:
            url = self.host + ":" + str(path) if self.ssh else str(path)
            ref = info[1] if self.opt.ref == "HEAD" else self.opt.ref
            check(
                info[1] != "refs/heads/pull-skill/shared" or ref == SHARED,
                "only pull the shared branch",
            )
            tip = fetch(
                p, url, ref, info[2] if ref == info[1] else None, ssh=self.sshcmd
            )
            files = None
        check(probe(path, self.ssh) == info, "source changed during transfer")
        self.pins[name] = (
            path,
            info,
            fingerprint(files) if files is not None else None,
        )
        return (
            tip,
            files,
            "no Git repository existed; transferred via " + self.transport,
        )

    def recheck(self, name):
        # A Git-only input is the immutable revision fetched in the freshly recomputed plan.
        if self.bundle:
            return
        path, info, fp = self.pins[name]
        check(probe(path, self.ssh) == info, "source changed before publication")
        if fp:
            files = snapshot_ssh(self, path) if self.ssh else inventory(path)
            check(fingerprint(files) == fp, "snapshot changed before publication")


# The notice is data inside the successor's history, not a second callable SKILL.md.
# Also accept origin.json for a single prototype. Never follow the hint automatically.
NOTICES = r"""
set -eu
cd -P "$1"
for d in * */*; do
  [ -f "$d/SKILL.md" ] || continue
  [ ! -L "$d" ] && [ ! -L "${d%%/*}" ] && [ ! -L "$d/references" ] && [ ! -L "$d/references/supersedes" ] || continue
  for f in "$d/references/origin.json" "$d"/references/supersedes/*.json; do
    [ -f "$f" ] && [ ! -L "$f" ] || continue
    [ "$(wc -c < "$f")" -lt 16384 ] || continue
    printf '%s\0' "${d##*/}"; cat "$f"; printf '\0'
  done
done
"""


def _git_notices(peer):
    for name, sub in peer.subs.items():
        for path, obj in _catalog_blobs(peer.repo, peer.rev, sub, "references", 16384):
            match = re.fullmatch(
                rf"references/(?:origin|supersedes/({NAME.pattern}))\.json", path
            )
            if match:
                yield name, match[1], e.git(peer.repo, "cat-file", "blob", obj).stdout


def successors(peer):
    import json

    if peer.single:
        return {}
    if peer.bundle:
        records = _git_notices(peer)
    else:
        fields = shell(NOTICES, peer.root, ssh=peer.ssh).split(b"\0")
        records = ((n.decode(), None, v) for n, v in zip(fields[::2], fields[1::2]))
    out = {}
    for n, expected, v in records:
        try:
            notice = json.loads(v)
        except ValueError:
            continue
        if (
            not isinstance(notice, dict)
            or notice.get("schema") != 1
            or n not in peer.items
        ):
            continue
        old = notice.get("prototype")
        if (
            isinstance(old, str)
            and NAME.fullmatch(old)
            and (expected is None or old == expected)
            and notice.get("replacement") == n
            and old != n
        ):
            out.setdefault(old, set()).add(n)
    return {k: sorted(v) for k, v in out.items()}
