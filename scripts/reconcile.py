"""Explicit, isolated two-parent integration. No resolution is inferred by Git policy."""

import re
import shutil
import tempfile
from pathlib import Path

import engine as e
import policy
import sources as s
from engine import check, git, oid, text


def ordinary_request(opt):
    return (
        opt.ref == "HEAD"
        and not opt.subdir
        and not opt.diagnose_enclosing
        and not opt.extra
        and not opt.commit_local
        and not opt.adapt
        and not opt.adopt
        and not opt.document_platform
        and not opt.from_library
        and not opt.working_file
    )


def validate(opt):
    if opt.from_library or opt.committed_source or opt.reconcile or opt.resolved:
        src = opt.source or ""
        if not opt.host and (
            "://" in src or not re.fullmatch(r"[\w.@-]+:(?:/.*|~/.*)", src)
        ):
            # Reject incompatible transports before Peer can fetch a whole library.
            local = Path(src).expanduser()
            check(
                "://" not in src
                and not re.match(r"^[\w.-]+@[\w.-]+:", src)
                and local.is_dir()
                and not ((local / "HEAD").is_file() and (local / "objects").is_dir()),
                "use a local or SSH working directory, not a Git endpoint",
            )
    if opt.independent_receiver:
        check(
            opt.name and not opt.all and not opt.diagnose_enclosing and not opt.adopt,
            "independent receiver requires a single named skill, not adoption",
        )
    if opt.from_library is not None or opt.working_file:
        check(
            opt.name
            and not opt.all
            and opt.personal_peer
            and opt.ref == "HEAD"
            and not opt.subdir
            and not opt.extra
            and not opt.diagnose_enclosing
            and not opt.review_baseline
            and not opt.reconcile
            and not opt.resolved
            and opt.committed_source is None
            and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", opt.from_library or ""),
            "use --from-library FULL_HEAD with prior personal trust and one named directory source only",
        )
    if opt.reconcile or opt.resolved or opt.committed_source is not None:
        check(
            opt.name and not opt.all and ordinary_request(opt),
            "resolve one named ordinary skill at HEAD; do not combine with other transformations",
        )
    if opt.reconcile:
        check(
            opt.op == "inspect" and not opt.work_copy and not opt.review,
            "--reconcile is a separate, inspection-only workspace",
        )
    if opt.committed_source is not None:
        check(
            opt.personal_peer
            and re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", opt.committed_source),
            "--committed-source requires prior personal trust and an exact full peer HEAD",
        )
    check(opt.resolved is None or opt.resolved, "missing resolved path")


def library_admin(root):
    admin = root / ".git"
    check(
        admin.is_dir()
        and not admin.is_symlink()
        and text(root, "rev-parse", "--show-toplevel") == str(root),
        "not an ordinary skills library repository",
    )
    # Both layouts publish into the parent's working tree. Check on every
    # inspection and publication pass, before resolving HEAD or walking trees.
    e.check_hooks(root)
    partial = git(
        root,
        "config",
        "--includes",
        "--name-only",
        "--get-regexp",
        r"^(extensions\.partialclone|remote\..*\.(promisor|partialclonefilter))$",
        ok=(0, 1),
    )
    check(
        partial.returncode == 1
        and not any((admin / "objects/pack").glob("*.promisor")),
        "partial or promisor library repository; review manually",
    )
    return admin


def check_category(root, d):
    admin = d.parent / ".git"
    check(
        d.parent == root or not (admin.exists() or admin.is_symlink()),
        "category belongs to a repository",
    )


def independent(root, d):
    """Do not touch paths owned by a library index, even a staged deletion."""
    admin = library_admin(root)
    check_category(root, d)
    check(
        not d.exists() or ((d / ".git").is_dir() and not (d / ".git").is_symlink()),
        "require an independent receiver checkout or vacant path",
    )
    rel = d.relative_to(root).as_posix().casefold()
    check(
        not ((admin / "index.lock").exists() or (admin / "MERGE_HEAD").exists()),
        "busy library repository",
    )
    head = oid(root)
    check(head, "parent repository needs a committed baseline")
    # Literal pathspecs miss differently cased paths and gitlinks at a parent
    # component. Read names (never contents) including entries staged for deletion.
    for args in (("ls-files", "-z"), ("ls-tree", "-rz", "--name-only", head)):
        for raw in git(root, *args).stdout.split(b"\0"):
            if raw:
                path = raw.decode(errors="surrogateescape").casefold()
                check(
                    path != rel
                    and not path.startswith(rel + "/")
                    and not rel.startswith(path + "/"),
                    "parent repository owns this path; reconcile it separately",
                )
    return head


PIN = r"""
set -eu
export GIT_OPTIONAL_LOCKS=0 GIT_NO_REPLACE_OBJECTS=1 GIT_TERMINAL_PROMPT=0 GIT_NO_LAZY_FETCH=1
cd -P "$1"
[ "$PWD" = "$1" ] && [ -d .git ] && [ ! -L .git ] || exit 21
g(){ git -c core.fsmonitor=false "$@"; }
branch=$(g symbolic-ref -q HEAD)
case "$branch" in refs/heads/pull-skill/local) exit 22;; refs/heads/*) :;; *) exit 22;; esac
if g show-ref --verify --quiet refs/heads/pull-skill/shared; then exit 23; else test "$?" = 1; fi
g rev-parse --verify 'HEAD^{commit}'
"""


def verify_commit(peer, n):
    check(not peer.bundle, "--committed-source needs a working directory")
    path = peer.root / peer.items[n]
    check(peer.ssh or path.resolve() == path, "linked source directory")
    status = s.probe(path, peer.ssh, allow_dirty=True)
    check(status[0] != "plain", "source is not a checkout")
    check(
        s.shell(PIN, path, ssh=peer.ssh, max_bytes=128).decode().strip()
        == peer.opt.committed_source,
        "peer HEAD changed or mismatched",
    )
    return status[0] == "dirty"


def acquire_commit(peer, n, p, row):
    dirty = verify_commit(peer, n)
    path = peer.root / peer.items[n]
    url = peer.host + ":" + str(path) if peer.ssh else str(path)
    # Reject a moving HEAD without first fetching the unapproved revision.
    pin = peer.opt.committed_source
    tip = e.fetch(p, url, pin, pin, ssh=peer.sshcmd)
    check(verify_commit(peer, n) == dirty, "source status changed")
    row.update(commit_only=True, pending_excluded=dirty)
    return tip, None, ""


def workspace(p, n, tip, row, approved):
    here = oid(p)
    base = text(p, "merge-base", here, tip, ok=(0, 1))
    check(
        base and base not in (here, tip),
        "reconciliation requires related, divergent commits",
    )
    policy.inspect_files(e.tree_files(p, base), approved)
    policy.inspect_files(e.tree_files(p, here), approved)
    policy.history(p, here, approved)
    # Never copy installed Git administration, local-only branches or ignored files.
    parent = Path(tempfile.mkdtemp(prefix="resolve-", dir=p.parent.parent))
    try:
        d = parent / n
        e.init(d)
        for label, rev in [("receiver", here), ("incoming", tip)]:
            e.fetch(d, str(p), rev, rev)
            git(d, "branch", label, rev)
        git(d, "checkout", "-q", "-B", "main", here)
        merged = git(
            d,
            "merge",
            "--no-ff",
            "--no-commit",
            tip,
            ok=(0, 1),
            person=True,
            identity_from=p,
        )
        conflicts = git(d, "diff", "--name-only", "--diff-filter=U", "-z").stdout.split(
            b"\0"
        )
        names = [e.safe_path(path.decode()) for path in conflicts if path]
        check(
            bool(names) == bool(merged.returncode)
            and oid(d, "MERGE_HEAD") == tip
            and oid(d) == here,
            "unexpected merge state; do not publish",
        )
        check(
            not any(policy.sensitive_path(path) for path in names),
            "private conflict paths; inspect privately",
        )
        row.update(
            action="RESOLVE_IN_PRIVATE",
            review_required=True,
            reconciliation={
                "base": base,
                "workspace": str(d),
                "conflicts": sorted(names),
                "local": here,
                "incoming": tip,
                "next": "Analyze both deltas, resolve deliberately, test, review and commit the two-parent merge here. Inspect again with --resolved.",
            },
        )
    except BaseException:
        # Only a validated workspace handed back for review should survive.
        shutil.rmtree(parent)
        raise


def accept(p, n, tip, row, approved, location):
    d = Path(location)
    check(
        d.is_absolute()
        and d.resolve(strict=True) == d
        and d.parent.parent == p.parent.parent
        and d.name == n
        and d.parent.name.startswith("resolve-")
        and not d.parent.stat().st_mode & 0o077,
        "use this profile’s exact private resolution workspace",
    )
    before = s.probe(d)
    check(
        before[1] == "HEAD" and text(d, "symbolic-ref", "HEAD") == "refs/heads/main",
        "use the ordinary workspace main branch",
    )
    r = e.fetch(p, str(d), "HEAD", before[0])
    here = oid(p)
    # Require exactly one integration commit with the two *current* parents;
    # a stale, unrelated, rebased or subsequently amended history cannot slip in.
    check(
        text(p, "show", "-s", "--format=%P", r) == here + " " + tip
        and text(p, "merge-base", here, tip, ok=(0, 1)) not in ("", here, tip),
        "resolution parents changed; repeat reconciliation",
    )
    policy.history(p, r, approved)
    files = e.tree_files(p, r)
    policy.inspect_files(files, approved)
    check(s.parsed_header(files)[0]["name"] == n, "resolved skill identity changed")
    check(
        not any(
            re.search(rb"(?m)^(?:<{7}|>{7}|\|{7})(?:[ \t]|$)", data)
            for _, data in files.values()
        ),
        "unresolved conflict markers in reviewed candidate",
    )
    check(s.probe(d) == before, "resolution changed while fetching")
    check(
        e.integrate(p, r) == "FAST_FORWARD" and oid(p) == r and e.ancestor(p, tip, r),
        "resolution cannot fast-forward both tips",
    )
    row.update(resolution=r, return_ancestor=True)
    return "RESOLVED"
