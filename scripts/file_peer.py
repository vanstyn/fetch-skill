"""Read ordinary skill files, using Git only for explicit repository locators."""

import inspect
import io
import json
import os
import re
import shlex
import stat
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote, urlsplit

import agent_source as agents
import child_env
import engine as e
import launch
import sources
from engine import Stop, check, safe_path
from policy import CREDENTIAL_PATTERN, sensitive_path
from sources import NAME

# A skill root's .git can be a file. Directory exclusions, in contrast,
# must not hide ordinary programs such as scripts/venv.
METADATA = {".git", ".ds_store"}
GIT_MARKERS = tuple(f".{g}{i}{t}" for g in "gG" for i in "iI" for t in "tT")
SKIP_DIRS = (
    {name.casefold() for name in e.CACHE}
    | METADATA
    | {
        ".cache",
        ".venv",
        ".tox",
        ".nox",
        "venv",
        "node_modules",
    }
)


def _excluded_file(path):
    *parents, leaf = path.casefold().split("/")
    return leaf in METADATA or not SKIP_DIRS.isdisjoint(parents)


@contextmanager
def _directory(path, parent=None, *, plain_only=False, identities=None):
    # Walk component by component: O_NOFOLLOW alone protects only the last.
    fd = None
    try:
        for part in Path(path).parts:
            check(
                part not in ("..", "//") and part.casefold() != ".git",
                "unsafe directory",
            )
            next_fd = os.open(
                part,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW,
                dir_fd=parent if fd is None else fd,
            )
            if fd is not None:
                os.close(fd)
            fd = next_fd
            if identities is not None:
                info = os.fstat(fd)
                identities.append((info.st_dev, info.st_ino))
            if plain_only:
                # Check before reading any child, regardless of scandir order.
                # Fixed lookups also cover case-sensitive hosts without listing
                # unrelated ancestor directories or following a worktree link.
                for marker in GIT_MARKERS:
                    try:
                        os.stat(marker, dir_fd=fd, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    raise Stop("unexpected Git worktree; inspect privately")
        check(fd is not None, "empty directory name")
        yield fd
    finally:
        if fd is not None:
            os.close(fd)


def _check_path(rel):
    parts = safe_path(rel).split("/")
    for part in parts:
        check(
            not sensitive_path(part)
            and not re.search(
                r"(?:^|[._ -])(?:credentials?|secrets?|passwords?|passwd|tokens?|api[_-]?key|"
                r"id_(?:rsa|ed25519|ecdsa|dsa)|private[_-]?key|netrc|pfx|p12|pem|kdbx|"
                r"cookies?|(?:auth|oauth2?)\.json|config\.ya?ml)(?:[._ -]|$)|"
                r"^(?:\.ssh|\.aws|\.gnupg|\.pypirc|\.gitconfig)$",
                part,
                re.IGNORECASE,
            ),
            "sensitive file or runtime data; review privately",
        )
        check(not part.startswith("-") and ":" not in part, "unsafe file name")
        check(part.casefold() != "skill.md" or rel == "SKILL.md", "nested skill")


def _read(fd, name, left):
    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    check(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_mode & 0o7000,
        "ordinary files required; no symlinks or hard links",
    )
    check(0 <= info.st_size <= left, "oversized skill")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=fd), "rb") as f:

        def verify():
            now = os.fstat(f.fileno())
            check(
                os.path.samestat(info, now)
                and info.st_ctime_ns == now.st_ctime_ns
                and info.st_size == now.st_size
                and now.st_nlink == 1,
                "file changed during read",
            )

        verify()
        data = f.read(info.st_size + 1)
        verify()
    check(len(data) == info.st_size, "file changed during read")
    check(not CREDENTIAL_PATTERN.search(data), "sensitive file; review privately")
    return bool(info.st_mode & 0o111), data


@contextmanager
def _checked_directory(path, parent=None, *, plain_only=False):
    # File mode allows Git at and above the skill root. Plain history must
    # revalidate that whole path after the probe. Both reject nested checkouts.
    restricted = plain_only or parent is not None
    before, after = [], []
    with _directory(path, parent, plain_only=restricted, identities=before) as fd:
        yield fd
        # Re-walk before releasing buffered results. A skill can retain its
        # inode even when moved under a new ancestor at the same path.
        with _directory(path, parent, plain_only=restricted, identities=after):
            check(before == after, "directory changed during read")


def _snapshot(directory, left, require_skill=True, *, plain_only=False):
    result = {}

    def walk(fd, prefix):
        nonlocal left
        with os.scandir(fd) as entries:
            for entry in entries:
                name = entry.name
                directory_entry = entry.is_dir(follow_symlinks=False)
                if name.casefold() in (SKIP_DIRS if directory_entry else METADATA):
                    continue
                rel = prefix + name
                _check_path(rel)
                if directory_entry:
                    with _checked_directory(name, fd) as child:
                        walk(child, rel + "/")
                else:
                    check(len(result) < 2000, "too many files")
                    result[rel] = _read(fd, name, left)
                    left -= len(result[rel][1])

    with _checked_directory(directory, plain_only=plain_only) as fd:
        check(not require_skill or _descriptor(fd), "missing SKILL.md")
        walk(fd, "")
        check(not require_skill or "SKILL.md" in result, "missing SKILL.md")
    return result


def inventory(directory: Path, *, require_skill=False, plain_only=False):
    try:
        return e.validate(
            _snapshot(
                directory.absolute(), e.MAX_SIZE, require_skill, plain_only=plain_only
            )
        )
    except (OSError, ValueError, RecursionError):
        raise Stop("unreadable, linked or invalid skill directory") from None


def _descriptor(fd):
    try:
        info = os.stat("SKILL.md", dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "invalid skill descriptor")
    return True


def _catalog(path, mode):
    base = Path(path).expanduser().absolute()
    paths = []

    def visit(fd, prefix):
        with os.scandir(fd) as entries:
            for entry in entries:
                if entry.name.startswith(".") or entry.name.casefold() in SKIP_DIRS:
                    continue
                check(not entry.is_symlink(), "linked catalog entry")
                if entry.is_dir(follow_symlinks=False):
                    with _directory(entry.name, fd) as child:
                        rel = prefix + entry.name
                        if _descriptor(child):
                            check(not sensitive_path(rel), "invalid catalog entry")
                            paths.append(rel)
                        elif not prefix:
                            visit(child, rel + "/")

    with _directory(base) as fd:
        # --host selects a profile, never a skill rooted at the profile itself.
        if mode != "home" and _descriptor(fd):
            check(not sensitive_path(base.name), "invalid catalog entry")
            return str(base.parent), True, [base.name]
        if mode != "path":
            try:
                info = os.stat("skills", dir_fd=fd, follow_symlinks=False)
            except FileNotFoundError:
                if mode == "home":
                    raise
            else:
                check(
                    not stat.S_ISLNK(info.st_mode)
                    and (mode != "home" or stat.S_ISDIR(info.st_mode)),
                    "linked or invalid library",
                )
                if stat.S_ISDIR(info.st_mode):
                    with _directory("skills", fd) as library:
                        if mode == "home" or not _descriptor(library):
                            visit(library, "")
                            return str(base / "skills"), False, sorted(paths)
        visit(fd, "")
    return str(base), False, sorted(paths)


def _notices(root, *paths, plain_only=False):
    # No tree snapshots for discovery: parse just the two registry locations
    # at the source. Don't transmit free-form fields from a sibling's JSON.
    records = []

    def collect(out, fd, name, expected, new):
        try:
            _check_path(name)
            record = json.loads(_read(fd, name, 16383)[1])
        except (Stop, ValueError, OSError, RecursionError):
            return
        if not isinstance(record, dict) or record.get("schema") != 1:
            return
        old = record.get("prototype")
        if (
            isinstance(old, str)
            and NAME.fullmatch(old)
            and old != new
            and expected in (None, old)
            and record.get("replacement") == new
            and not sensitive_path(old)
        ):
            out.append([old, new])

    def supersedes(refs, new):
        pending = []
        try:
            with (
                _checked_directory("supersedes", refs) as folder,
                os.scandir(folder) as entries,
            ):
                for entry in entries:
                    if entry.name.endswith(".json") and NAME.fullmatch(entry.name[:-5]):
                        collect(pending, folder, entry.name, entry.name[:-5], new)
        except (Stop, OSError, ValueError):
            return []  # An absent or unsafe supersedes/ doesn't invalidate origin.json.
        return pending

    for path in paths:
        try:
            new = Path(path).name
            with _checked_directory(Path(root) / path, plain_only=plain_only) as skill:
                if not _descriptor(skill):
                    continue
                with _checked_directory("references", skill) as refs:
                    pending = []
                    collect(pending, refs, "origin.json", None, new)
                    pending.extend(supersedes(refs, new))
            records.extend(pending)
        except (Stop, OSError, ValueError):
            continue  # Absent or unsafe notice directories aren't evidence.
    return records


def _remote(ssh, action, *args, guard=None):
    # Ship only trusted receiver functions, never a peer script or interpreter
    # from the skill. No site hooks, bytecode, cwd imports, or tar of a tree.
    helpers = [check, safe_path, sensitive_path, _directory, _descriptor]
    plain_only = action.startswith("plain-")
    action = action.removeprefix("plain-")
    if action in ("files", "notices"):
        helpers += [_checked_directory, _check_path, _read]
    if action in ("agents", "identity") or guard:
        helpers.extend(
            [agents.valid_id, agents.profile_path, agents.live, agents.identity]
        )
    if action == "agents":
        helpers.append(agents.ids)
        body = "print(json.dumps(ids(sys.argv[1], _directory)))"
    elif action == "identity":
        body = "print(json.dumps(identity(sys.argv[1],sys.argv[2],_directory)))"
    elif action == "files":
        helpers.append(_snapshot)
        body = """
for path, (executable, raw) in _snapshot(sys.argv[1], limit, plain_only=plain_only).items():
    sys.stdout.buffer.write(f"{int(executable)} {len(raw)} {path}\\n".encode() + raw)
sys.stdout.buffer.write(b"end\\n")
"""
    elif action == "notices":
        helpers.append(_notices)
        body = "print(json.dumps(_notices(*sys.argv[1:], plain_only=plain_only)))"
    else:
        helpers.append(_catalog)
        body = "print(json.dumps(_catalog(*sys.argv[1:])))"
    if guard:
        # Buffer the bounded response until a second identity check. Keep
        # profile data as arguments, never interpolate it into Python code.
        root, name, pin = guard
        args = (root, name, json.dumps(pin), *args)
        body = (
            """
import io
root,name,expected=sys.argv[1:4]
del sys.argv[1:4]
def validate():
    check(identity(root,name,_directory)==json.loads(expected), "source changed")
    home=profile_path(root,name)
    path=Path(sys.argv[1]).expanduser().absolute()
    check(path==home if catalog else path.is_relative_to(home/"skills"), "wrong source")
validate()
output=sys.stdout
sys.stdout=io.TextIOWrapper(io.BytesIO(), encoding="utf-8")
"""
            + body
            + """
sys.stdout.flush()
validate()
output.buffer.write(sys.stdout.buffer.getvalue())
sys.stdout=output
"""
        )
    script = (
        f"""
import json, os, re, stat, sys
from contextlib import contextmanager
from pathlib import Path
Stop = ValueError
CREDENTIAL_PATTERN = re.compile({CREDENTIAL_PATTERN.pattern!r})
NAME = re.compile({NAME.pattern!r})
METADATA = {METADATA!r}
GIT_MARKERS = {GIT_MARKERS!r}
SKIP_DIRS = {SKIP_DIRS!r}
plain_only = {plain_only}
catalog = {action == "catalog"}
limit = {e.MAX_SIZE}
"""
        + "\n".join(inspect.getsource(f) for f in helpers)
        + "\n"
        + body
    )
    command = "cd / && PATH=/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin python3 -I -S -B - "
    command += shlex.join(list(map(str, args))) + " 2>/dev/null"
    maximum = e.MAX_SIZE + 2000 * 4200 if action == "files" else 2 * 1024 * 1024
    return sources._bounded([*ssh, command], child_env.ssh(), script, maximum)


def notice_pairs(peer, batch, *, plain_only=False):
    """Read registry identifiers only and validate them against this batch."""
    action = "plain-notices" if plain_only else "notices"
    try:
        records = (
            json.loads(
                _remote(
                    peer.ssh,
                    action,
                    peer.root,
                    *batch,
                    guard=getattr(peer, "guard", None),
                )
            )
            if peer.ssh
            else _notices(peer.root, *batch, plain_only=plain_only)
        )
        check(isinstance(records, list), "invalid notice list")
        for record in records:
            check(isinstance(record, list) and len(record) == 2, "invalid notice")
            old, new = record
            check(
                isinstance(old, str)
                and NAME.fullmatch(old)
                and not sensitive_path(old)
                and isinstance(new, str)
                and peer.items.get(new) in batch
                and old != new,
                "invalid notice names",
            )
            yield old, new
    except (ValueError, RecursionError):
        raise Stop("invalid notice list") from None


def _unpack(data):
    # The peer may ignore the script. Accept only bounded, complete ordinary
    # file records and reapply all path/content checks on the receiver.
    stream, files, left = io.BytesIO(data), {}, e.MAX_SIZE
    while (header := stream.readline(4200)) != b"end\n":
        m = re.fullmatch(rb"([01]) ([0-9]{1,8}) (.+)\n", header)
        check(m and len(files) < 2000, "invalid SSH file record")
        name, size = m[3].decode(), int(m[2])
        check(not _excluded_file(name), "unexpected cache data")
        _check_path(name)
        check(name not in files and size <= left, "duplicate or oversized SSH file")
        raw = stream.read(size)
        check(len(raw) == size, "truncated SSH file")
        files[name] = (m[1] == b"1", raw)
        left -= size
    check(not stream.read(1), "unexpected SSH data")
    return e.validate(files)


def read_ssh(ssh, path, *, plain_only=False, guard=None):
    """Read a single bounded skill and recheck the sender's untrusted reply."""
    try:
        files = _unpack(
            _remote(ssh, "plain-files" if plain_only else "files", path, guard=guard)
        )
    except (OSError, ValueError):
        raise Stop("invalid source files") from None
    check("SKILL.md" in files, "missing SKILL.md")
    for _, raw in files.values():
        check(not CREDENTIAL_PATTERN.search(raw), "sensitive file; review privately")
    return files


def _locator(opt):
    check(
        not (getattr(opt, "extra", None) or opt.from_library or opt.diagnose_enclosing),
        "unsupported file source option",
    )
    src = opt.source or ""
    check(
        isinstance(src, str)
        and src.isprintable()
        and (bool(opt.host) and not src or not opt.host and src.strip()),
        "select one source",
    )
    if opt.name is not None:
        sources.name_ok(opt.name)
    direct = re.fullmatch(r"([\w.@-]+):(/.*|~/.*)", src) if "://" not in src else None
    if opt.host or direct:
        host = opt.host or direct[1]
        check(
            host.lower() not in {"file", "http", "https", "ssh", "git"} or opt.host,
            "invalid locator",
        )
        if opt.user is not None:
            host = opt.user + "@" + host
        check(
            re.fullmatch(r"(?:\w[\w.-]*@)?\w[\w.-]*", host, re.ASCII),
            "invalid SSH host",
        )
        check(
            opt.port is None or type(opt.port) is int and 0 < opt.port < 65536,
            "invalid SSH port",
        )
        path = opt.hermes_home if opt.host else direct[2]
        check(
            isinstance(path, str)
            and path.startswith(("/", "~/"))
            and path.isprintable()
            and len(Path(path).parts) > 1
            and not set(";|`$&<>?#%").intersection(path)
            and "." not in path.split("/"),
            "invalid SSH directory",
        )
    else:
        check(
            opt.user is None and opt.port is None,
            "SSH options require an SSH directory",
        )
        if "://" in src or src.startswith("git@") and ":" in src:
            check(
                launch.locator(src),
                "invalid repository locator; do not embed credentials",
            )
            if "://" in src:
                url = urlsplit(src)
                path = unquote(url.path, errors="strict")
                check(url.scheme != "http" or opt.allow_http, "use HTTPS")
                check(not re.search(r"%(?![0-9A-Fa-f]{2})", src), "invalid URL escape")
            else:
                path = src.partition(":")[2]
                check(
                    not any(p.startswith("-") for p in path.split("/")),
                    "invalid repository path",
                )
            check(
                "\\" not in path and not CREDENTIAL_PATTERN.search(src.encode()),
                "invalid repository URL",
            )
            if opt.subdir:
                _check_path(opt.subdir)
            check(
                opt.ref
                and opt.ref.isprintable()
                and not opt.ref.startswith(("+", "-"))
                and not re.search(r"[:*^~ \\]", opt.ref),
                "invalid repository ref",
            )
            return "git-only", src, None
        host, path = None, src
    check(
        not opt.subdir and opt.ref == "HEAD",
        "refs and subdirectories require an explicit repository URL",
    )
    check(
        not set(":\\").intersection(path)
        and not path.startswith("-")
        and not {"..", ".git", "//"}.intersection(Path(path.casefold()).parts)
        and Path(path) != Path("/")
        and not CREDENTIAL_PATTERN.search(path.encode()),
        "unsafe source path",
    )
    # Validate the supplied base first. Joining earlier normalizes forbidden
    # components or makes a bare / or ~ appear to be a valid home.
    name = getattr(opt, "source_agent", None)
    if host and name and name != "default":
        check(agents.valid_id(name), "invalid agent ID")
        path = str(Path(path) / "profiles" / name)
    return "ssh" if host else "local", path, host


class Peer(sources.Peer):
    def __init__(self, opt, work, root):
        self.opt, self.work, self.ssh, self.items = opt, work, [], {}
        self.sshcmd = e.SSH[:]
        self.bundle = None
        self.pins = {}
        self.agent = getattr(opt, "source_agent", None)
        self.guard = None
        self.enclosed, self.extra_inventory, self.extras, self._extra_pins = (
            {},
            {},
            {},
            {},
        )
        try:
            self.transport, path, host = _locator(opt)
            if self.transport == "git-only":
                # The legacy constructor also auto-detects bare repositories.
                # Never call it with a filesystem path, even for discovery.
                check(
                    work.resolve() == work.absolute()
                    and not os.path.lexists(work / ".upstream"),
                    "fresh private scratch directory required",
                )
                super().__init__(opt, work, root)
                # Never inherit merge/deletion authority across branches or subtrees.
                self.key = e.digest(
                    json.dumps(
                        [self.key, opt.ref, self.exchange_ref, opt.subdir]
                    ).encode()
                )
                check(
                    not any(sensitive_path(rel) for rel in self.items.values()),
                    "invalid catalog entry",
                )
                return
            if host:
                self.host = host
                if opt.port is not None:
                    self.sshcmd.extend(["-p", str(opt.port)])
                self.ssh = self.sshcmd + [host]
                if self.agent:
                    pin = json.loads(
                        _remote(self.ssh, "identity", opt.agent_root, self.agent)
                    )
                    check(
                        isinstance(pin, list)
                        and len(pin) == 6
                        and all(type(i) is int for i in pin),
                        "invalid agent identity",
                    )
                    self.guard = (opt.agent_root, self.agent, pin)
                mode = "home" if opt.host else "path"
                directory, self.single, paths = json.loads(
                    _remote(self.ssh, "catalog", path, mode, guard=self.guard)
                )
                check(
                    isinstance(directory, str)
                    and directory.isprintable()
                    and Path(directory).is_absolute()
                    and not {"..", ".git", "//"}.intersection(
                        Path(directory.casefold()).parts
                    )
                    and type(self.single) is bool
                    and not (mode == "home" and self.single)
                    and isinstance(paths, list)
                    and all(isinstance(p, str) for p in paths)
                    and (not self.single or len(paths) == 1 and "/" not in paths[0]),
                    "invalid SSH catalog",
                )
                # A peer cannot replace the requested directory with a different
                # absolute path. Only the expansion of ~/ belongs to the host.
                expected = Path(path)
                if mode == "home":
                    expected /= "skills"
                actual = Path(directory) / (paths[0] if self.single else "")
                if expected.is_absolute():
                    check(actual == expected, "redirected SSH catalog")
                else:
                    suffix = expected.parts[1:]
                    check(
                        suffix and actual.parts[-len(suffix) :] == suffix,
                        "redirected SSH catalog",
                    )
            else:
                if self.agent:
                    pin = agents.identity(opt.agent_root, self.agent, _directory)
                    self.guard = (opt.agent_root, self.agent, pin)
                directory, self.single, paths = _catalog(
                    path, "home" if self.agent else "local"
                )
                self.check_identity()
        except (OSError, TypeError, ValueError, RuntimeError):
            raise Stop("invalid or inaccessible source directory") from None
        self.root = Path(directory)
        check(self.ssh or self.agent or self.root != root, "source and target coincide")
        for rel in paths:
            check(not sensitive_path(rel), "invalid catalog entry")
            sources.register(self.items, rel)
        check(self.items or opt.compare_empty, "no source skills found")
        locator = f"{host}:{directory}:{opt.port}" if self.ssh else directory
        if self.agent:
            locator = json.dumps(["agent", self.transport, locator, self.agent, pin])
        self.key = e.digest(locator.encode())

    def check_identity(self):
        if self.guard and not self.ssh:
            root, name, pin = self.guard
            check(
                agents.identity(root, name, _directory) == pin,
                "source agent changed; inspect again",
            )

    def shared(self, name, directory):
        return bool(
            self.agent
            and not self.ssh
            and directory.exists()
            and (self.root / self.items[name]).samefile(directory)
        )

    def acquire(self, name, p):
        # Inheriting the URL constructor must not expose checkout acquisition.
        raise Stop("file-only peer; request files by name")

    def _files(self, name):
        check(isinstance(name, str) and name in self.items, "unknown source skill")
        if not self.bundle and not self.ssh:
            self.check_identity()
            result = inventory(self.root / self.items[name], require_skill=True)
            self.check_identity()
            return result
        try:
            if self.bundle:
                sub = self.subs[name]
                tree = self.rev + (":" + sub if sub else "")
                names = e.git(self.repo, "ls-tree", "-rz", "--name-only", tree).stdout
                for path in names.split(b"\0"):
                    if path:
                        _check_path(path.decode())
                files = e.tree_files(self.repo, tree)
                files = {p: v for p, v in files.items() if not _excluded_file(p)}
            else:
                return read_ssh(
                    self.ssh, self.root / self.items[name], guard=self.guard
                )
        except (OSError, ValueError):
            raise Stop("invalid source files") from None
        for rel, (_, data) in files.items():
            _check_path(rel)
            check(
                not CREDENTIAL_PATTERN.search(data), "sensitive file; review privately"
            )
        check("SKILL.md" in files, "missing SKILL.md")
        return files

    def files(self, name):
        files = self._files(name)
        self.pins[name] = e.fingerprint(files)
        return files

    def recheck(self, name):
        check(isinstance(name, str) and name in self.pins, "missing source snapshot")
        check(
            e.fingerprint(self._files(name)) == self.pins[name],
            "snapshot changed before publication",
        )

    def notices(self):
        if self.single:
            return {}
        if self.bundle:
            return {
                old: names
                for old, names in sources.successors(self).items()
                if not sensitive_path(old)
            }
        self.check_identity()
        paths = list(self.items.values())
        out = {}
        for i in range(0, len(paths), 128):
            for old, new in notice_pairs(self, paths[i : i + 128]):
                out.setdefault(old, set()).add(new)
        self.check_identity()
        return {k: sorted(v) for k, v in out.items()}
