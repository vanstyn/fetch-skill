"""Git plumbing. All writes are against disposable or newly prepared checkouts."""

import hashlib
import os
import re
import shlex
import subprocess
import unicodedata
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

import child_env

SSH = [
    "ssh",
    "-oBatchMode=yes",
    "-oStrictHostKeyChecking=yes",
    "-oUpdateHostKeys=no",
    "-oForwardAgent=no",
    "-oForwardX11=no",
    "-oClearAllForwardings=yes",
    "-oConnectTimeout=12",
    "-oRequestTTY=no",
]


class Stop(Exception):
    """Only sanitized, actionable diagnostics go to the caller."""


class MergeConflict(Stop):
    """The caller knows whether the conflicting input has its own Git history."""


def check(ok, why):
    if not ok:
        raise Stop(why)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def command(args, *, cwd=None, data=None, env=None, ok=(0,), limit=120, label=None):
    try:
        out = subprocess.run(
            args,
            check=False,
            cwd=cwd,
            input=data if data is not None else b"",
            capture_output=True,
            timeout=limit,
            env=child_env.base() if env is None else env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Stop(f"{label or args[0]}: {type(exc).__name__}") from exc
    if out.returncode not in ok:
        # Git may echo userinfo, server banners, hook output or a sensitive path.
        clues = (
            b"permission denied",
            b"host key verification failed",
            b"connection refused",
            b"could not resolve",
            b"authentication failed",
            b"not a git repository",
            b"no space left",
            b"not found",
            b"bad object",
            b"not possible to fast-forward",
        )
        hint = next(
            (x.decode() for x in clues if x in out.stderr.lower()), "inspect privately"
        )
        raise Stop(f"{label or args[0]} failed ({out.returncode}): {hint}")
    return out


def check_hooks(p):
    # A relative hooksPath can make published files into hooks, even without
    # a checkout. Inspect effective config in the owning repo; never override it.
    configured = git(p, "config", "--includes", "--get", "core.hooksPath", ok=(0, 1))
    check(configured.returncode == 1, "configured core.hooksPath; review manually")


IDENTITY_ERROR = "no usable receiver Git identity; check git config"
_identity_source = ContextVar("identity_source", default=None)


@contextmanager
def receiver_identity(path):
    # Copying .git doesn't preserve includeIf.gitdir. Keep only the installed
    # checkout's path; a plan that creates no commits needs no identity probe.
    if path is not None:
        admin = path / ".git"
        if admin.is_symlink() or not admin.is_dir():
            path = None
    restore_point = _identity_source.set(path)
    try:
        yield
    finally:
        _identity_source.reset(restore_point)


def valid_identity_field(value):
    return value.strip() and value.isprintable() and not set(value).intersection("<>")


def identity_config(p, *, global_only=False):
    # Git can silently strip delimiters or replace an empty role with user.*.
    # Check the last raw value for each key; absence alone permits inference.
    section = "user" if global_only else "(user|author|committer)"
    raw = git(
        p,
        "config",
        *(["--global"] if global_only else []),
        "--null",
        "--get-regexp",
        rf"^{section}\.(name|email)$",
        ok=(0, 1),
    ).stdout
    fields = {}
    for entry in raw.decode(errors="surrogateescape").split("\0"):
        if entry:
            key, _, value = entry.partition("\n")
            fields[key] = value
    check(all(valid_identity_field(v) for v in fields.values()), IDENTITY_ERROR)
    return fields


def native_identity(p, role):
    # Probe both roles before setting any overrides: Git decides whether it can
    # infer an identity (including user.useConfigOnly). Never report its values.
    result = git(p, "var", f"GIT_{role}_IDENT", ok=(0, 128))
    match = re.fullmatch(
        r"([^<>]+) <([^<>]+)> [0-9]+ [+-][0-9]{4}\n",
        result.stdout.decode(errors="surrogateescape"),
    )
    check(
        not result.returncode
        and match
        and all(valid_identity_field(v) for v in match.groups()),
        IDENTITY_ERROR,
    )
    return match.groups()


def commit_identity(p):
    configured = {}
    core = child_env.getenv("PULL_SKILL_MODEL_CORE")
    if core is not None:
        # Receiver opt-in only. Accept a short public label, not a runtime ID.
        check(
            re.fullmatch(r"[A-Za-z]{1,20}(?:-?[0-9]{1,2}(?:\.[0-9]{1,2})?)?", core),
            "expected a short model family label",
        )
        configured = identity_config(p, global_only=True)
    if "user.name" in configured and "user.email" in configured:
        author = recorder = configured["user.name"]
        email = recorder_email = configured["user.email"]
    else:
        identity_config(p)
        author, email = native_identity(p, "AUTHOR")
        recorder, recorder_email = native_identity(p, "COMMITTER")
    if core is not None:
        recorder = f"{recorder} (Hermes/{core})"
        recorder_email = ""
    else:
        agent = child_env.getenv("PULL_SKILL_AGENT_NAME")
        check(agent is None or valid_identity_field(agent), IDENTITY_ERROR)
        author = agent or f"{author}'s Hermes"
        recorder = agent or f"{recorder}'s Hermes"
    return {
        "GIT_AUTHOR_NAME": author,
        "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": recorder,
        "GIT_COMMITTER_EMAIL": recorder_email,
    }


def git(p, *args, person=False, identity_from=None, ssh=None, **kw):
    if args[0] in {
        "add",
        "apply",
        "branch",
        "checkout",
        "commit",
        "fetch",
        "init",
        "merge",
        "merge-tree",
        "rm",
        "update-ref",
        "write-tree",
    }:
        check_hooks(p)
    # Peer supplies SSH options even for file and HTTPS endpoints. Only the
    # actual SSH transport needs a socket, never the preceding config probe.
    use_ssh = (
        args[0] in {"fetch", "ls-remote"}
        and "--" in args[:-1]
        and child_env.ssh_source(args[args.index("--") + 1])
    )
    env = child_env.git(use_ssh=use_ssh)
    env.update(
        GIT_TERMINAL_PROMPT="0",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_NO_LAZY_FETCH="1",
        GIT_OPTIONAL_LOCKS="0",
        GIT_ALLOW_PROTOCOL="file:ssh:https:http",
        GIT_SSH_COMMAND=shlex.join(ssh or SSH),
    )
    if person:
        env.update(commit_identity(_identity_source.get() or identity_from or p))
    cmd = [
        "git",
        "-c",
        "core.fsmonitor=false",
        "-c",
        "gc.auto=0",
        "-c",
        "maintenance.auto=false",
        "-c",
        "fetch.fsckObjects=true",
        "-c",
        "fetch.recurseSubmodules=false",
        "-c",
        "submodule.recurse=false",
        "-c",
        "credential.interactive=false",
        *args,
    ]
    return command(cmd, cwd=p, env=env, label="git " + args[0], **kw)


def text(p, *args, **kw):
    return git(p, *args, **kw).stdout.decode().rstrip("\n")


def init(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    git(path, "init", "-q", "-b", "main")


def fetch(path, source, ref, expected=None, ssh=None):
    check(
        ref and not ref.startswith(("-", "+")) and not any(c in ref for c in ":*^~ \\"),
        "select one exact branch, tag, or commit",
    )
    git(
        path,
        "fetch",
        "--no-tags",
        "--no-recurse-submodules",
        "--",
        source,
        ref,
        ssh=ssh,
    )
    tip = text(path, "rev-parse", "--verify", "FETCH_HEAD^{commit}")
    check(not expected or tip == expected, "source tip changed; re-plan")
    check(
        text(path, "rev-parse", "--is-shallow-repository") == "false",
        "incomplete source history",
    )
    return tip


def oid(path, ref="HEAD"):
    return text(path, "rev-parse", "-q", "--verify", ref + "^{commit}", ok=(0, 1))


def integrate(path, tip):
    have = oid(path)
    if not have:
        git(path, "checkout", "-q", "-B", "main", tip)
        return "INSTALL"
    if have == tip:
        return "IDENTICAL"
    check(
        text(path, "merge-base", have, tip, ok=(0, 1)),
        "unrelated histories: review adoption; no forced merge",
    )
    if ancestor(path, tip, have):
        return "LOCAL_AHEAD"
    if ancestor(path, have, tip):
        git(path, "merge", "--ff-only", tip)
        return "FAST_FORWARD"
    trial = git(
        path, "merge-tree", "--write-tree", "--name-only", "-z", have, tip, ok=(0, 1)
    )
    fields = trial.stdout.partition(b"\0\0")[0].split(b"\0")
    if trial.returncode:
        raise MergeConflict(
            "merge conflict: "
            + ", ".join(x.decode(errors="replace") for x in fields[1:10])
        )
    git(path, "merge", "--no-commit", "--no-ff", tip, person=True)
    save(path, "Reconcile skill histories with " + tip)
    check(
        text(path, "rev-parse", "HEAD^{tree}") == fields[0].decode(),
        "merge changed during commit",
    )
    return "MERGED"


def ancestor(p, a, b):
    return git(p, "merge-base", "--is-ancestor", a, b, ok=(0, 1)).returncode == 0


def save(p, message, *, identity_from=None):
    tree = text(p, "write-tree")
    if (core := child_env.getenv("PULL_SKILL_MODEL_CORE")) is not None:
        # Keep existing snapshot/scope trailers in the same final block.
        gap = "\n" if "\n\nPull-Skill-" in message else "\n\n"
        message = f"[AI] {message.rstrip()}{gap}Co-Authored-By: Hermes/{core}"
    git(p, "commit", "-qm", message, person=True, identity_from=identity_from)
    check(text(p, "rev-parse", "HEAD^{tree}") == tree, "hook changed reviewed tree")
    return oid(p)


MAX_SIZE = 32 * 1024 * 1024
CACHE = {".DS_Store", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}


def safe_path(name):
    check(
        name and len(name) < 1024 and "\\" not in name and name.isprintable(),
        "unsafe path",
    )
    parts = name.split("/")
    check(
        all(
            p not in {"", ".", ".."}
            and p.casefold() != ".git"
            and not p.endswith((" ", "."))
            for p in parts
        ),
        "unsafe or nested Git path",
    )
    return name


def validate(files):
    check(
        len(files) <= 2000 and sum(len(v[1]) for v in files.values()) <= MAX_SIZE,
        "oversized skill; inspect manually",
    )
    names = {}
    for f in files:
        parts = safe_path(f).split("/")
        for i in range(1, len(parts) + 1):
            prefix = "/".join(parts[:i])
            key = unicodedata.normalize("NFC", prefix).casefold()
            check(
                names.setdefault(key, prefix) == prefix
                and (prefix == f or prefix not in files),
                "path collision (case, Unicode, or file/directory)",
            )
    return files


def inventory(root, omit_cache=True):
    result = {}
    size = 0

    def fail(exc):
        raise exc

    for d, dirs, files in os.walk(root, onerror=fail):
        for name in list(dirs) + files:
            p = Path(d) / name
            if p == root / ".git":
                if name in dirs:
                    dirs.remove(name)
                continue
            if omit_cache and name in CACHE:
                if name in dirs:
                    dirs.remove(name)
                continue
            check(not p.is_symlink(), "symlink: supply ordinary files instead")
            if name in dirs:
                continue
            size += p.stat().st_size
            check(p.is_file() and size <= MAX_SIZE, "special file or size limit")
            result[p.relative_to(root).as_posix()] = (
                bool(p.stat().st_mode & 0o111),
                p.read_bytes(),
            )
    return validate(result)


def fingerprint(files):
    return digest(
        repr(sorted((k, x, digest(data)) for k, (x, data) in files.items())).encode()
    )


def materialize(path, files):
    for name, (ex, data) in validate(files).items():
        dest = path / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        with dest.open("xb") as f:
            f.write(data)
        dest.chmod(0o700 if ex else 0o600)


def import_snapshot(p, files, source_id, why):
    # Keep the upstream changes on a separate line: a peer deletion is NOT a local deletion.
    import tempfile

    ref = "refs/pull-skill/snapshots/" + source_id
    previous = oid(p, ref)
    head = oid(p)
    with tempfile.TemporaryDirectory(dir=p.parent) as temp:
        snap = Path(temp)
        init(snap)
        if previous:
            fetch(snap, str(p), ref, previous)
            git(snap, "checkout", "--detach", previous)
            git(snap, "rm", "-qr", "--", ".")
        materialize(snap, files)
        check(
            not text(
                snap, "ls-files", "--others", "--ignored", "--exclude-standard", "-z"
            ),
            "ignored payload in snapshot: review source before import",
        )
        git(snap, "add", "--", ".")
        tree = text(snap, "write-tree")
        check(
            tree_files(snap, tree) == files,
            "snapshot bytes or executable modes changed during staging",
        )
        if previous and tree == text(p, "rev-parse", previous + "^{tree}"):
            tip = previous
        elif not previous and head:
            check(
                tree == text(p, "rev-parse", "HEAD^{tree}"),
                "no proven common snapshot: review adoption",
            )
            tip = head
        else:
            tip = save(
                snap,
                "Import "
                + p.name
                + ": "
                + why
                + "\n\nPull-Skill-Snapshot: "
                + source_id,
                # The temporary repo lacks the receiver's local identity policy.
                identity_from=p,
            )
            fetch(p, str(snap), "HEAD", tip)
        git(p, "update-ref", ref, tip)
    kind = integrate(p, tip)
    return ("IMPORTED" if kind == "INSTALL" else kind), tip


def tree_files(p, tip):
    """Inspect *objects*, before checkout; do not honor .gitattributes export omissions."""
    out = git(p, "ls-tree", "-rlz", tip).stdout
    size = 0
    blobs = []
    for entry in out.split(b"\0"):
        if not entry:
            continue
        meta, raw = entry.split(b"\t", 1)
        mode, kind, obj, n = meta.split()
        check(
            mode in (b"100644", b"100755") and kind == b"blob",
            "symlink or submodule not supported",
        )
        size += int(n)
        check(size <= MAX_SIZE and len(blobs) < 2000, "oversized skill")
        blobs.append((safe_path(raw.decode()), mode == b"100755", obj))
    raw = git(
        p, "cat-file", "--batch", data=b"".join(x + b"\n" for _, _, x in blobs)
    ).stdout
    files = {}
    i = 0
    for path, ex, obj in blobs:
        end = raw.index(b"\n", i)
        got, kind, size = raw[i:end].split()
        check(got == obj and kind == b"blob", "missing blob")
        i = end + 1 + int(size)
        files[path] = (ex, raw[end + 1 : i])
        i += 1
    return validate(files)
