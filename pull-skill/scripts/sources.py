"""Catalog and read-only transports. No source hooks, config or working data are copied with Git."""

import io
import os
import re
import selectors
import shlex
import subprocess
import tarfile
import time
import urllib.parse
from pathlib import Path

import engine as e
import yaml
from engine import Stop, check, command, digest, fetch, fingerprint, inventory

NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
SHARED = "refs/heads/pull-skill/shared"
LOCAL = "pull-skill/local"
DIRTY = "uncommitted staged, unstaged or untracked changes; review on owning agent"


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
if [ "${2:-}" = exact ]; then
    g status --porcelain=v1 -z --untracked-files=all --ignore-submodules=none
else
    st=$(g status --porcelain=v1 --untracked-files=all --ignore-submodules=none)
    [ -z "$st" ] || { echo dirty; exit; }
fi
branch=$(g symbolic-ref -q HEAD) || { echo detached; exit; }
if [ "${2:-}" = exact ]; then
    case "$branch" in refs/heads/*) :;; *) echo wrongbranch; exit;; esac
fi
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


def _bounded(cmd, env, script, max_bytes):
    # Limit *received* bytes even if a remote tar or Git ignores sender-side limits.
    # Only short, fixed shell scripts go to stdin. Do not buffer remote diagnostics.
    deadline = time.monotonic() + 120
    data = bytearray()
    try:
        with (
            subprocess.Popen(
                cmd,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            ) as proc,
            selectors.DefaultSelector() as sel,
        ):
            try:
                proc.stdin.write(script.encode())
                proc.stdin.close()
                sel.register(proc.stdout, selectors.EVENT_READ)
                while True:
                    check(
                        sel.select(deadline - time.monotonic()), "source read timeout"
                    )
                    block = os.read(proc.stdout.fileno(), 65536)
                    if not block:
                        break
                    data.extend(block)
                    check(len(data) <= max_bytes, "source read exceeds byte limit")
                check(
                    proc.wait(timeout=deadline - time.monotonic()) == 0,
                    "source read failed; inspect privately",
                )
            finally:
                if proc.poll() is None:
                    proc.kill()
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Stop("unable to read bounded source data") from exc
    return bytes(data)


def shell(script, *args, ssh=(), max_bytes=None):
    cmd = ["sh", "-s", "--", *map(str, args)]
    if ssh:
        cmd = [*ssh, shlex.join(cmd)]
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("GIT_") or k in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")
    }
    if max_bytes is not None:
        return _bounded(cmd, env, script, max_bytes)
    if script == NOTICES:
        return _bounded(cmd, env, script, 2 * 1024 * 1024)
    return command(
        cmd,
        env=env,
        data=script.encode(),
        label="SSH inspection" if ssh else "checkout inspection",
    ).stdout


def probe(path, ssh=(), allow_dirty=False, *, extras=()):
    if extras:
        # Only a literal untracked status record can be exempt. Never use Git
        # pathspec exclusions: those would also hide edits to tracked files.
        raw = shell(PROBE, path, "exact", ssh=ssh, max_bytes=2 * 1024 * 1024)
        *changes, report = raw.split(b"\0")
        allowed = {b"?? " + path.encode() for path in extras}
        if any(change not in allowed for change in changes):
            report = b"dirty"
    else:
        report = shell(PROBE, path, ssh=ssh)
    words = report.decode().strip().split()
    if words == ["plain"]:
        return ("plain", "", "")
    if words == ["dirty"] and allow_dirty:
        return ("dirty", "", "")
    if len(words) != 4 or words[0] != "git":
        reason = {
            "dirty": DIRTY,
            "enclosing": "enclosing repository; inspect with --diagnose-enclosing before considering a committed subtree",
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
if [ "${3:-}" = exact ]; then
    [ "$PWD" = "${base%/}" ] || exit 23
    [ "$2" != home ] || [ ! -L skills ] || exit 23
fi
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
        self.enclosed = {}
        self.extra_inventory = {}
        self.extras = {}
        self._extra_pins = {}
        src = opt.source or ""
        library = getattr(opt, "from_library", None)
        if library:
            import enclosed

            enclosed.request(opt)
        exact = bool(getattr(opt, "extra", []) or library)
        direct = (
            re.fullmatch(r"([\w.@-]+):(/.*|~/.*)", src) if "://" not in src else None
        )
        if opt.host or direct:
            check(not library or opt.host, "use --host for an SSH library")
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
                shell(
                    LIST,
                    base,
                    "home" if opt.host else "path",
                    "exact" if exact else "",
                    ssh=self.ssh,
                    **({"max_bytes": 2 * 1024 * 1024} if library else {}),
                )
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
            check(not library, "--from-library requires a working directory")
            check(
                not getattr(opt, "diagnose_enclosing", False),
                "diagnostic requires an accessible directory, not a Git endpoint",
            )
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
            self.exchange_ref = SHARED if shared else opt.ref
            self.rev = fetch(
                self.repo,
                src,
                self.exchange_ref,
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
            supplied = Path(src).expanduser()
            self.root = supplied.resolve(strict=True)
            check(
                not exact or self.root == supplied.absolute(),
                "use a physical source path for --from-library or --extra",
            )
            if (self.root / "SKILL.md").is_file():
                self.single = True
                self.items = {name_ok(self.root.name): self.root.name}
                self.root = self.root.parent
            else:
                if (self.root / "skills").is_dir() and not (
                    self.root / "skills/SKILL.md"
                ).exists():
                    self.root /= "skills"
                    check(not library or not self.root.is_symlink(), "linked library")
                self.items = catalog(self.root)
            check(self.root != root, "source and target coincide")
            src = str(self.root)
        # A verified, empty directory is a useful comparison target on a new
        # agent. An inaccessible catalog, failed probe or empty Git URL isn't.
        check(
            self.items or (getattr(opt, "compare_empty", False) and not self.bundle),
            "no source skills found",
        )
        self.key = digest(src.encode())

    def _snapshot(self, name, path, selected, *, first=False):
        import supplements

        if not self.ssh:
            check(path.resolve() == path, "linked source directory")
        info = probe(path, self.ssh, allow_dirty=True, extras=selected)
        if info[0] == "plain":
            check(not selected, "--extra requires a Git checkout")
            return info, None, {}
        listing, stamp = supplements.metadata(self, name)
        check(listing, "source changed during inventory")
        if first:
            self.extra_inventory[name] = listing
        check(info[0] != "dirty", DIRTY)
        if selected:
            check(
                info[1] == self.opt.ref == "HEAD",
                "--extra requires an ordinary active Git HEAD",
            )
            check(
                set(selected) <= set(listing["untracked"] + listing["ignored"]),
                "--extra must name an untracked or ignored file in this skill",
            )
            files, content = supplements.payload(self, name, selected)
            return info, (stamp, content), files
        return info, stamp, {}

    def acquire(self, name, p):
        import supplements

        rel = self.items[name]
        for table in (
            self.pins,
            self._extra_pins,
            self.extras,
            self.extra_inventory,
            self.enclosed,
        ):
            table.pop(name, None)
        if getattr(self.opt, "from_library", None) and name == self.opt.name:
            import enclosed

            return enclosed.acquire(self, name, self.root / rel)
        selected = supplements.parse(getattr(self.opt, "extra", []) or []).get(name, [])
        if self.bundle:
            check(not selected, "--extra unavailable for Git-only sources")
            sub = self.subs[name]
            if sub:
                return (
                    None,
                    e.tree_files(self.repo, self.rev + ":" + sub),
                    "committed subtree " + sub + " at " + self.rev,
                )
            return fetch(p, str(self.repo), self.rev, self.rev), None, ""
        path = self.root / rel
        info, stamp, extras = self._snapshot(name, path, selected, first=True)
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
        check(
            self._snapshot(name, path, selected)[:2] == (info, stamp),
            "source changed during transfer",
        )
        if selected:
            self.extras[name] = extras
        self._extra_pins[name] = selected, stamp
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
        if name in self.enclosed:
            import enclosed

            return enclosed.recheck(self, name)
        # A Git-only input is the immutable revision fetched in the freshly recomputed plan.
        if self.bundle:
            return
        path, info, fp = self.pins[name]
        selected, stamp = self._extra_pins[name]
        check(
            self._snapshot(name, path, selected)[:2] == (info, stamp),
            "source changed before publication",
        )
        if fp:
            files = snapshot_ssh(self, path) if self.ssh else inventory(path)
            check(fingerprint(files) == fp, "snapshot changed before publication")


# The notice is data inside the successor's history, not a second callable SKILL.md.
# Also accept origin.json for a single prototype. Never follow the hint automatically.
NOTICES = r"""
set -eu
export GIT_OPTIONAL_LOCKS=0 GIT_NO_REPLACE_OBJECTS=1 GIT_NO_LAZY_FETCH=1 GIT_TERMINAL_PROMPT=0 LC_ALL=C
cd -P "$1"
scope=$2; shift 2
g(){ git -c core.fsmonitor=false "$@"; }
notice_path(){
  # Reject embedded newlines before the line-oriented grammar check.
  case "$1" in *[!a-z0-9_./-]*) return 1;; esac
  printf '%s\n' "$1" | grep -Eq '^references/(origin|supersedes/[a-z0-9][a-z0-9_-]{0,63})\.json$'
}
for d do
  [ -f "$d/SKILL.md" ] || continue
  [ ! -L "$d" ] && [ ! -L "${d%%/*}" ] && [ ! -L "$d/.git" ] || continue
  if [ -e "$d/.git" ]; then
    [ -d "$d/.git" ] || continue
    (
      cd -P "$d"
      [ "$(g rev-parse --show-toplevel)" = "$PWD" ] || exit 0
      if g show-ref --verify --quiet refs/heads/pull-skill/shared; then
        ref=refs/heads/pull-skill/shared
      else
        [ "$?" -eq 1 ] || exit 0
        branch=$(g symbolic-ref -q HEAD) || exit 0
        [ "$branch" != refs/heads/pull-skill/local ] || exit 0
        ref=HEAD
      fi
      rev=$(g rev-parse --verify "$ref^{commit}" 2>/dev/null) || exit 0
      # Discard a failed sibling's partial listing before reading any blobs.
      entries=$(g ls-tree -rl "$rev" -- references/origin.json references/supersedes) || exit 0
      printf '%s\n' "$entries" |
        while read -r mode kind obj len path; do
          [ "$mode" = 100644 ] && [ "$kind" = blob ] && [ "$len" -lt 16384 ] || continue
          notice_path "$path" || continue
          printf '%s %s %s\n' "${d##*/}" "$path" "$len"
          g cat-file blob "$obj"
        done
    )
    continue
  fi
  [ "$scope" = library ] || continue
  # Match PROBE: an enclosing checkout is not an unversioned skill.
  ancestor=$PWD/$d
  while [ -n "$ancestor" ]; do
    if [ -e "$ancestor/.git" ] || [ -L "$ancestor/.git" ]; then continue 2; fi
    ancestor=${ancestor%/*}
  done
  [ ! -L "$d/references" ] && [ ! -L "$d/references/supersedes" ] || continue
  for f in "$d/references/origin.json" "$d"/references/supersedes/*.json; do
    [ -f "$f" ] && [ ! -L "$f" ] || continue
    path=${f#"$d/"}
    notice_path "$path" || continue
    [ "$(find "$f" -prune -type f -links 1 -size -16384c -print)" = "$f" ] || continue
    len=$(wc -c < "$f")
    printf '%s %s %d\n' "${d##*/}" "$path" "$len"; cat "$f"
  done
done
"""


def _peer_notices(peer):
    # A named operation can consult committed registry entries but never a
    # plain sibling's private files. Limit both catalog scope and response size.
    scope = "library" if getattr(peer.opt, "all", False) else "committed"
    # Notice discovery reads a mutable exchange tip, not the requested pin.
    pinned = getattr(peer.opt, "committed_source", None) or getattr(
        peer.opt, "from_library", None
    )
    paths = [
        path for name, path in peer.items.items() if not pinned or name != peer.opt.name
    ]
    for i in range(0, len(paths), 128):
        raw = io.BytesIO(
            shell(NOTICES, peer.root, scope, *paths[i : i + 128], ssh=peer.ssh)
        )
        while header := raw.readline():
            m = re.fullmatch(
                rb"([a-z0-9_-]+) references/(?:origin|supersedes/([a-z0-9_-]+))\.json ([0-9]{1,5})\n",
                header,
            )
            check(m and int(m[3]) < 16384, "invalid notice metadata")
            data = raw.read(int(m[3]))
            check(len(data) == int(m[3]), "incomplete notice")
            yield m[1].decode(), m[2].decode() if m[2] else None, data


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
        records = _peer_notices(peer)
    out = {}
    for n, expected, v in records:
        try:
            notice = json.loads(v)
        except (ValueError, RecursionError):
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
