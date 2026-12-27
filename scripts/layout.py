"""Receiver-owned file snapshots. Never stage or commit in a shared library."""

import json

import continuity
import engine as e
import policy
import reconcile
import supplements
from engine import check, git, text


def managed(path):
    admin = path / ".git"
    return admin.exists() or admin.is_symlink()


def choose(root, dest, n, opt):
    reconcile.check_category(root, dest)
    existing = managed(dest)
    wants_repo = (
        opt.independent_receiver or opt.layout == "independent" or n in opt.adopt
    )
    check(
        not (opt.layout == "files" and (existing or wants_repo)),
        "files mode cannot replace or create a Git checkout",
    )
    if existing or wants_repo:
        check(
            not managed(root) or opt.independent_receiver,
            "verify separate checkout under library; use --independent-receiver",
        )
        return "independent"
    return "library" if managed(root) else "files"


def library_state(root, dest):
    """Bind only the scoped tree/index. Do not read unrelated file contents."""
    admin = reconcile.library_admin(root)
    check(
        not any(
            (admin / item).exists()
            for item in (
                "index.lock",
                "MERGE_HEAD",
                "CHERRY_PICK_HEAD",
                "REVERT_HEAD",
                "rebase-apply",
                "rebase-merge",
                "sequencer",
            )
        ),
        "busy library repository",
    )
    head = e.oid(root)
    check(head, "parent repository needs a committed baseline")
    rel = dest.relative_to(root).as_posix()
    prefix = rel.casefold() + "/"

    def entries(args, index=False):
        found = {}
        for line in git(root, *args).stdout.split(b"\0"):
            if not line:
                continue
            meta, raw = line.split(b"\t", 1)
            path = raw.decode(errors="surrogateescape")
            key = path.casefold() + "/"
            check(
                not prefix.startswith(key), "library owns target as a file or gitlink"
            )
            if not key.startswith(prefix):
                continue
            check(path.startswith(rel + "/"), "case alias in library")
            if index:
                mode, oid, stage = meta.split()
                check(stage == b"0", "unmerged library entry")
            else:
                mode, _, oid = meta.split()
            check(mode in (b"100644", b"100755"), "library link or special entry")
            found[path] = (mode, oid)
        return found

    tracked = entries(("ls-tree", "-rz", head))
    check(
        tracked == entries(("ls-files", "-sz"), True),
        "staged library changes; preserve first",
    )
    check(
        bool(tracked) == dest.exists(),
        "untracked or missing library skill; preserve first",
    )
    if tracked:
        flags = git(root, "ls-files", "-vz", "--", rel).stdout.split(b"\0")
        check(
            all(not item or item.startswith(b"H ") for item in flags),
            "hidden library index changes",
        )
        check(
            e.tree_files(root, head + ":" + rel) == e.inventory(dest, False),
            "library checkout differs from committed files; preserve local changes first",
        )
    return head


def recheck(root, dest, row, n, opt):
    check(choose(root, dest, n, opt) == row["layout"], "receiver layout changed")
    if row["layout"] == "library":
        current = library_state(root, dest)
    elif opt.independent_receiver:
        current = reconcile.independent(root, dest)
    else:
        return
    check(current == row["library_head"], "receiver library changed")


def previous_source(root, n, row, source_id, before):
    """Return None only for first contact. Never look past a mismatched publication."""
    base = root.parent / "pull-skill" / "transactions"
    check(not base.is_symlink(), "linked transaction state")
    logs = sorted(
        base.glob("*/journal.json"), key=lambda f: f.lstat().st_mtime_ns, reverse=True
    )
    for path in logs:
        check(
            not path.is_symlink() and not path.parent.is_symlink(),
            "linked transaction log",
        )
        report = json.loads(path.read_bytes())
        if report.get("status") != "COMMITTED" or n not in report.get("selected", []):
            continue
        old = report["rows"][n]
        # Selecting an identical copy verifies bytes but publishes nothing.
        # It cannot establish a baseline or replace the last real publication.
        if old.get("path") != row["path"] or old.get("action") == "IDENTICAL":
            continue
        check(
            report.get("target") == str(root)
            and report.get("source_id") == source_id
            and old.get("source_path") == row["source_path"]
            and old.get("enclosing", {}).get("subdir")
            == row.get("enclosing", {}).get("subdir"),
            "snapshot source or path changed; preserve and reconcile separately",
        )
        check(
            before is not None and old.get("installed_snapshot") == before,
            "receiver differs from last published snapshot; preserve and reconcile separately",
        )
        return old
    return None


def prepare_files(peer, root, dest, p, n, row, files, tip, prior):
    """Approve only the exact payload, with no checkout of incoming code or Git metadata."""
    import consolidate

    opt = peer.opt
    check(
        not (
            n in opt.commit_local
            or n in opt.document_platform
            or n in opt.review_baseline
            or any(arg.partition("=")[0] == n for arg in opt.adapt)
            or (n == opt.name and (opt.reconcile or opt.resolved))
        ),
        "operation requires an independent repository; no silent conversion",
    )
    incoming = files
    extras = peer.extras.get(n, {})
    check(
        sorted(extras) == sorted(supplements.parse(opt.extra).get(n, [])),
        "extra requested but unavailable",
    )
    if extras:
        check(not set(extras).intersection(files), "supplement collision")
        files = e.validate({**files, **extras})
        policy.inspect_files(files)
        row["supplements"] = {
            path: {"sha256": e.digest(data), "executable": ex, "bytes": len(data)}
            for path, (ex, data) in extras.items()
        }
    consolidate.check_record(incoming, files)
    if prior:
        policy.inspect_files(prior)
    before = e.fingerprint(prior) if prior else None
    after = e.fingerprint(files)
    row.update(
        local_snapshot=before,
        snapshot=after,
        source_path=(peer.subs[n] or ".") if peer.bundle else peer.items[n],
        source_commit=peer.rev if peer.bundle else tip,
        history_installed=False,
    )
    if "enclosing" in row:
        row["source_ancestry"] = (
            "not checked: scoped snapshot only; no parent history acquired"
        )
    # Validate even on identical replays and after a receiver-side deletion.
    old = previous_source(root, n, row, peer.key, before)
    if old:
        previous = old.get("source_commit")
        revision = row["source_commit"]
        # A Git-only subtree has no standalone tip in p. Its parent revision
        # and history are available in the already acquired upstream repo.
        repo = peer.repo if peer.bundle else p
        check(
            bool(previous) == bool(revision)
            and (
                not revision
                or (
                    e.oid(repo, previous) == previous
                    and e.ancestor(repo, previous, revision)
                )
            ),
            "snapshot source history changed direction; reconcile separately",
        )
        check(
            set(old.get("supplements", {})) <= set(files),
            "previous supplemental file missing",
        )
    adopt = getattr(opt, "adopt_input", None) if n == opt.name else None
    if adopt is not None:
        # Input claims are not proof of provenance. Only the separately supplied
        # exact owner pin can authorize a first-contact, file-only replacement.
        check(
            old is None
            and prior
            and prior != files
            and before == adopt == row.get("consolidation", {}).get("matched_input"),
            "no matching original for first-contact adoption",
        )
        row["adopt_input"] = adopt
    if prior and prior != files:
        if old is None and adopt is None:
            # First transfer into a tracked library: the owner's exact subtree must
            # already occur in this source history. Never guess by name/version.
            tree = (
                text(root, "rev-parse", row["library_head"] + ":" + row["path"])
                if row["layout"] == "library"
                else None
            )
            check(
                tip
                and tree
                and tree in text(p, "log", "--format=%T", tip).splitlines(),
                "no matching snapshot or receiver edited; preserve and reconcile separately",
            )
        row["changes"] = {
            name: "added"
            if name not in prior
            else "removed"
            if name not in files
            else "modified"
            for name in sorted(set(prior) | set(files))
            if prior.get(name) != files.get(name)
        }
    if row["layout"] == "library":
        check_visible(root, dest, files)
        row["parent_changes"] = (
            "Working files only. Review and commit in the library separately."
        )
    row["new_decisions"] = continuity.retain(
        continuity.decisions(prior),
        continuity.decisions(files),
        continuity.decisions(files),
    )
    supplements.check_requirements(files, row)
    policy.migration(
        policy.contract(prior, n) if prior else {}, policy.contract(files, n), row
    )
    check(
        row.get("mode") not in ("adapted", "pseudo-portable"),
        "private adaptations require an independent checkout",
    )
    policy.assess(files, n, p.parent, row, opt.personal_peer)
    # A separate tree, built from inspected bytes, not an export of the staging repo.
    target = p.parent / n
    target.mkdir(mode=0o700)
    e.materialize(target, files)
    check(e.inventory(target, False) == files, "snapshot materialization mismatch")
    row.update(
        action="INSTALL"
        if not prior
        else "IDENTICAL"
        if prior == files
        else "UPDATE_FILES",
        content_equal=files == incoming,
        behind=bool(prior and prior != files),
    )


def check_visible(root, dest, files):
    rel = dest.relative_to(root).as_posix()
    paths = b"".join((rel + "/" + path).encode() + b"\0" for path in files)
    check(
        git(root, "check-ignore", "--stdin", "-z", data=paths, ok=(0, 1)).returncode
        == 1,
        "library would ignore part of this skill",
    )


def verify(dest, row, root=None):
    if root is not None and row["layout"] == "library":
        reconcile.library_admin(root)
        check(e.oid(root) == row["library_head"], "parent HEAD moved")
        check_visible(root, dest, e.inventory(dest, False))
    check(
        not managed(dest)
        and e.fingerprint(e.inventory(dest, False)) == row["snapshot"],
        "installed snapshot changed",
    )
    row.update(installed_snapshot=row["snapshot"], discovered=True)
