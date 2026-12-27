"""Inventory the active receiver's library. Never modify that checkout."""

import json
import os
import re
import shutil
import stat
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import child_env
import engine as e
import policy
import reconcile
import sources
from engine import check, git, text


def entries(repo, rev):
    trees, files = {}, {}
    for item in git(repo, "ls-tree", "-rtz", rev).stdout.split(b"\0"):
        if item:
            meta, path = item.decode().split("\t", 1)
            mode, kind, oid = meta.split()
            e.safe_path(path)
            if mode == "040000" and kind == "tree":
                trees[path] = oid
            else:
                check(
                    mode in ("100644", "100755") and kind == "blob", "link or gitlink"
                )
                files[path] = (mode, oid)
    return trees, files


def fail(exc):
    raise exc


def regular(p):
    info = p.lstat()
    check(
        stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and not info.st_mode & 0o7000,
        "link, special file or unsafe permissions",
    )
    return info


def guard(repo):
    admin = repo / ".git"
    check(
        admin.is_dir() and not admin.is_symlink(),
        "expected ordinary library; linked or missing Git store",
    )
    for d, dirs, files in os.walk(admin, onerror=fail):
        here = Path(d)
        # Even a read can refresh a shared index's mtime without core.splitIndex.
        if here == admin:
            check(
                not any(n.casefold().startswith("sharedindex.") for n in dirs + files),
                "unsupported split index",
            )
        for name in dirs:
            check(not (here / name).is_symlink(), "linked Git state")
        for name in files:
            regular(here / name)
            check(
                not name.endswith((".lock", ".promisor")),
                "locked or partial repository",
            )
            check(
                here != admin / "hooks" or name.endswith(".sample"),
                "review installed hooks",
            )
    for item in (
        "shallow",
        "commondir",
        "worktrees",
        "info/grafts",
        "objects/info/alternates",
        "MERGE_HEAD",
        "CHERRY_PICK_HEAD",
        "REVERT_HEAD",
        "rebase-apply",
        "rebase-merge",
        "BISECT_START",
        "sequencer",
    ):
        check(not (admin / item).exists(), "busy or non-standalone repository")
    reconcile.library_admin(repo)
    check(
        git(
            repo,
            "config",
            "--includes",
            "--name-only",
            "--get-regexp",
            r"^core\.(worktree|sparsecheckout|splitindex)$|^extensions\.worktreeconfig$|^init\.templatedir$",
            ok=(0, 1),
        ).returncode
        == 1,
        "unsupported repository configuration",
    )


def audit(root, tracked):
    # Compare actual bytes, not stat caches, clean filters or ignore rules.
    index, dirty = {}, set()
    for item in git(root, "ls-files", "-svz").stdout.split(b"\0"):
        if item:
            meta, path = item.decode().split("\t", 1)
            flag, mode, oid, stage = meta.split()
            index[path] = (mode, oid)
            if flag != "H" or stage != "0" or tracked.get(path) != index[path]:
                dirty.add(path)
    dirty.update(tracked.keys() - index.keys())
    owned = {p.casefold() for p in tracked.keys() | index.keys()}
    names, independent, skills, disk, unmanaged = {}, {}, {}, {}, []
    for d, dirs, files in os.walk(root, onerror=fail):
        repo = Path(d)
        rel = repo.relative_to(root).as_posix()
        check(
            ".git" not in files
            and all(not (repo / name).is_symlink() for name in dirs),
            "linked or nested checkout",
        )
        check(
            not any(n.casefold() == "skill.md" and n != "SKILL.md" for n in files),
            "descriptor case alias",
        )
        if "SKILL.md" in files:
            check(
                not any(rel.startswith(other + "/") for other in names.values()),
                "nested skill",
            )
            sources.register(names, rel)
        if ".git" in dirs:
            dirs.remove(".git")
            if repo != root:
                check(
                    "SKILL.md" in files
                    and not any(
                        p == rel or p.startswith(rel + "/") or rel.startswith(p + "/")
                        for p in owned
                    ),
                    "overlapping or unknown repository ownership",
                )
                regular(repo / "SKILL.md")
                guard(repo)
                ignored = (
                    git(root, "check-ignore", "-q", "--", rel, ok=(0, 1)).returncode
                    == 0
                )
                independent[rel] = {
                    "head": e.oid(repo),
                    "parent": "ignored" if ignored else "untracked",
                }
                check(independent[rel]["head"], "unborn independent repository")
                dirs.clear()
                continue
        if "SKILL.md" in files and rel + "/SKILL.md" in tracked:
            skills[rel] = []
        if not dirs and not files:
            unmanaged.append(rel + "/")
        for name in files:
            p = repo / name
            path = e.safe_path(p.relative_to(root).as_posix())
            mode = regular(p).st_mode
            if path in tracked:
                disk[path] = "100755" if mode & stat.S_IXUSR else "100644"
            else:
                unmanaged.append(path)
    dirty.update(tracked.keys() - disk.keys())
    paths = sorted(disk)
    for i in range(0, len(paths), 64):
        batch = paths[i : i + 64]
        ids = text(root, "hash-object", "--no-filters", "--", *batch).splitlines()
        dirty.update(
            p for p, oid in zip(batch, ids, strict=True) if tracked[p] != (disk[p], oid)
        )
    return {
        "skills": dict(sorted(skills.items())),
        "independent": independent,
        "dirty": sorted(dirty),
        "unmanaged": sorted(unmanaged),
    }


def plan(root, leave_extras=False):
    check(root.resolve(strict=True) == root, "linked profile or skills directory")
    guard(root)
    head = e.oid(root)
    check(head, "library needs a committed HEAD")
    branch = text(root, "symbolic-ref", "HEAD")
    refs = dict(
        line.split()
        for line in text(
            root, "for-each-ref", "--format=%(refname) %(objectname)"
        ).splitlines()
    )
    check(
        branch.startswith("refs/heads/") and refs.get(branch) == head,
        "ambiguous branch",
    )
    check(
        not any(ref.startswith("refs/replace/") for ref in refs),
        "replacement refs need manual review",
    )
    _, tracked = entries(root, head)
    report = dict(
        root=str(root), head=head, branch=branch, refs=refs, **audit(root, tracked)
    )
    skills = report["skills"]
    # An ignored registry outside every skill must never become part of a new
    # repository. Its path remains in the plan, not its potentially private bytes.
    report["leave_extras"] = leave_extras
    extra_block = any(
        not leave_extras
        or path.endswith("/SKILL.md")
        or path.startswith(tuple(rel + "/" for rel in skills))
        for path in report["unmanaged"]
    )
    if report["dirty"] or extra_block or not skills:
        return dict(
            report,
            error="dirty, unmanaged or no library skills; preserve and review first",
        )
    for rel in skills:
        md = root / rel / "SKILL.md"
        check(regular(md).st_size <= 400000, "oversize descriptor")
        meta, _ = sources.parsed_header({"SKILL.md": (False, md.read_bytes())})
        check(meta["name"] == md.parent.name, "skill identity mismatch")
    prefixes = tuple(s + "/" for s in skills)
    mixed, previous = {}, {}
    for line in text(root, "rev-list", "--reverse", "--parents", head).splitlines():
        rev, *parents = line.split()
        check(len(parents) <= 1, "merge history requires manual review")
        trees, files = entries(root, rev)
        changed = []
        for rel, history in skills.items():
            tree = trees.get(rel)
            if tree != (history[-1][1] if history else None):
                history.append([rev, tree])
                changed.append(rel)
        residual = {p: v for p, v in files.items() if not p.startswith(prefixes)}
        if previous != residual:
            changed.append("(residual)")
        if len(changed) > 1:
            mixed[rev] = changed
        previous = residual
    report.update(
        residual=sorted(previous),
        mixed=mixed,
        risks=[
            "Replay includes private messages, identities and deleted files. Only HEAD ancestry is considered; preserve all refs and leftovers separately."
        ],
    )
    report["id"] = e.digest(json.dumps(report, sort_keys=True).encode())
    return report


def export(root, dest, tree, expected):
    files = e.tree_files(root, tree)
    check(
        sources.parsed_header(files)[0]["name"] == dest.name, "skill identity mismatch"
    )
    policy.inspect_files(files)
    # Explicit tree/blob allowlist. No revision walk, clone, alternates or parent packs.
    dirs, blobs = entries(root, tree)
    ids = {tree, *dirs.values(), *(oid for _, oid in blobs.values())} - expected
    if ids:
        pack = git(
            root,
            "pack-objects",
            "--stdout",
            "--no-reuse-delta",
            "--window=0",
            data="".join(oid + "\n" for oid in sorted(ids)).encode(),
        ).stdout
        git(dest, "unpack-objects", "-q", data=pack)
        expected.update(ids)
    return files


def replay(root, dest, rev, tree, parent):
    # Replacing only tree and parent preserves both identities, timestamps with
    # original offsets and the exact message. Never carry a now-invalid signature.
    raw = git(root, "cat-file", "commit", rev).stdout
    header, sep, message = raw.partition(b"\n\n")
    keys = [line.partition(b" ")[0] for line in header.split(b"\n")]
    check(
        sep
        and keys
        in (
            [b"tree", b"author", b"committer"],
            [b"tree", b"parent", b"author", b"committer"],
        ),
        "signed or nonstandard commit; manual review required",
    )
    check(
        not policy.CREDENTIAL_PATTERN.search(raw),
        "sensitive metadata; review privately",
    )
    prefix = f"tree {tree}\n" + (f"parent {parent}\n" if parent else "")
    rewritten = prefix.encode() + b"\n".join(header.split(b"\n")[-2:]) + sep + message
    oid = text(dest, "hash-object", "-w", "-t", "commit", "--stdin", data=rewritten)
    check(git(dest, "cat-file", "commit", oid).stdout == rewritten, "replay mismatch")
    return oid


def fresh(root, dest, tree):
    message = "Start standalone history from reviewed skill snapshot\n"
    if (core := child_env.getenv("PULL_SKILL_MODEL_CORE")) is not None:
        message = f"[AI] {message}\nCo-Authored-By: Hermes/{core}\n"
    return text(
        dest,
        "commit-tree",
        tree,
        person=True,
        identity_from=root,
        data=message.encode(),
    )


def prepare(root, dest, history, mode):
    dest.mkdir(mode=0o700, parents=True)
    tree = history[-1][1]
    fmt = "sha1" if len(tree) == 40 else "sha256"
    git(dest, "init", "-q", "--template=", "--object-format=" + fmt, "-b", "main")
    guard(dest)
    expected = set()
    tip = None
    for rev, tree in history if mode == "replay" else history[-1:]:
        if tree:
            files = export(root, dest, tree, expected)
        else:
            tree = text(dest, "mktree", "-z")
            expected.add(tree)
        if mode == "replay":
            tip = replay(root, dest, rev, tree, tip)
        else:
            tip = fresh(root, dest, tree)
        expected.add(tip)
    git(dest, "update-ref", "HEAD", tip)
    git(dest, "read-tree", tip)
    e.materialize(dest, files)
    stored = text(
        dest, "cat-file", "--batch-all-objects", "--batch-check=%(objectname)"
    )
    check(
        set(stored.splitlines()) == expected
        and not text(
            dest, "fsck", "--full", "--strict", "--no-reflogs", "--unreachable"
        ),
        "unexpected or invalid objects",
    )
    check(
        e.oid(dest) == tip
        and text(dest, "write-tree") == tree == text(dest, "rev-parse", "HEAD^{tree}")
        and e.inventory(dest, False) == files,
        "candidate verification failed",
    )
    return tip


def rehearse(root, report, mode):
    work = Path(tempfile.mkdtemp(prefix="split-", dir=root.parent))
    try:
        prepared = {
            rel: prepare(root, work / rel, history, mode)
            for rel, history in report["skills"].items()
        }
        check(
            plan(root, report["leave_extras"]) == report, "stale plan during rehearsal"
        )
        report.update(review=str(work), prepared=prepared, mode=mode)
    except BaseException:
        shutil.rmtree(work)
        raise


def main():
    from hermes_constants import get_hermes_home

    args = sys.argv[1:]
    usage = "split [--leave-extras] [--replay PLANID | --fresh PLANID] (private rehearsal only)"
    if args in (["--help"], ["-h"]):
        print(usage)
        return
    leave_extras = args[:1] == ["--leave-extras"]
    if leave_extras:
        args = args[1:]
    check(
        not args
        or (
            len(args) == 2
            and args[0] in ("--replay", "--fresh")
            and re.fullmatch("[0-9a-f]{64}", args[1])
        ),
        usage,
    )
    os.umask(0o077)
    home = Path(get_hermes_home())
    explicit = child_env.getenv("HERMES_HOME")
    check(
        not explicit or Path(explicit).expanduser() == home,
        "linked or ambiguous profile",
    )
    root = home / "skills"
    check(root.is_dir() and not root.is_symlink(), "unsafe skills root")
    check(
        not any(
            (p / ".git").exists() or (p / ".git").is_symlink() or p.name == "skills"
            for p in root.parents
        ),
        "unexpected enclosing repository or skill root",
    )
    report = plan(root, leave_extras)
    if args and "error" not in report:
        check(args[1] == report["id"], "stale plan; inspect again")
        rehearse(root, report, args[0][2:])
    print(json.dumps(report, indent=2))
    if "error" in report:
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except (e.Stop, OSError, ValueError, RecursionError) as exc:
        print(
            json.dumps(
                {"error": str(exc) if isinstance(exc, e.Stop) else type(exc).__name__}
            )
        )
        sys.exit(1)
