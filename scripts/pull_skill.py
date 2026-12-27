"""Pinned inspection and receiver-only publication. See SKILL.md before use."""

import argparse
import fcntl
import json
import os
import shutil
import sys
import tempfile
import uuid
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import consolidate
import continuity
import engine as e
import layout
import policy
import reconcile
import supplements
from engine import Stop, check, digest, fingerprint, git, inventory, oid, text
from sources import Peer, catalog, name_ok, parsed_header, probe, successors


def token(obj):
    return digest(json.dumps(obj, sort_keys=True, ensure_ascii=True).encode())


def stamp(path):
    if not path.exists():
        return None
    files = []

    def fail(err):
        raise err

    for d, dirs, names in os.walk(path, onerror=fail):
        for n in sorted(dirs + names):
            p = Path(d) / n
            check(
                not p.is_symlink() and (p.is_dir() or p.is_file()),
                "unsupported local link or special file",
            )
            st = p.stat()
            files.append(
                (
                    str(p.relative_to(path)),
                    st.st_mode,
                    digest(p.read_bytes()) if p.is_file() else "",
                )
            )
    return token(sorted(files))


def destination(root, rel):
    d = root / rel
    check(
        not d.is_symlink() and not d.parent.is_symlink() and d.resolve() == d,
        "linked destination",
    )
    check(
        d.parent in (root, root / rel.split("/")[0])
        and (d.parent == root or not (d.parent / "SKILL.md").exists()),
        "overlapping skills",
    )
    return d


def include_supplements(p, n, peer, row, ignored, action, branched):
    """A requested external asset becomes a transparent, ordinary receiving commit."""
    extra = peer.extras.get(n, {})
    requested = supplements.parse(peer.opt.extra).get(n, [])
    check(
        sorted(extra) == sorted(requested),
        "requested extra unavailable; inspect source",
    )
    if not extra:
        return action
    files = e.tree_files(p, "HEAD")
    check(
        not branched and not peer.bundle and peer.opt.ref == "HEAD",
        "supplements require standalone ordinary Git",
    )
    check(
        not (set(ignored) & set(extra)), "ignored local path collision; review manually"
    )
    policy.inspect_files(extra)
    e.validate({**files, **extra})
    row["supplements"] = {
        f: {"sha256": digest(b), "bytes": len(b), "executable": x}
        for f, (x, b) in extra.items()
    }
    added = {}
    for f, v in extra.items():
        if f in files:
            check(
                files[f] == v, "supplement collision: " + f + "; reconcile explicitly"
            )
        else:
            check(not (p / f).exists(), "destination collision: " + f)
            added[f] = v
    if not added:
        return action
    e.materialize(p, added)
    # Literal pathspecs only: never use add-all or bring in another ignored file.
    git(p, "add", "-f", "--", *[":(literal)" + x for x in sorted(added)])
    e.save(
        p,
        "Track approved supplemental files from "
        + peer.transport
        + " outside source Git history\n\nPull-Skill-Source: "
        + row["source"],
    )
    check(
        e.tree_files(p, "HEAD") == {**files, **extra},
        "supplement content changed during commit",
    )
    return "SUPPLEMENTED"


def prepare(ctx, n, row):
    peer, root, work, local = ctx
    rel = local.get(n, peer.items[n])
    d = destination(root, rel)
    row["layout"] = layout.choose(root, d, n, peer.opt)
    snapshot = row["layout"] != "independent"
    p = work / (".incoming-" + n if snapshot else n)
    check(not d.exists() or n in local, "destination occupied; inspect before adopting")
    if row["layout"] == "library":
        row["library_head"] = layout.library_state(root, d)
    elif peer.opt.independent_receiver:
        row["library_head"] = reconcile.independent(root, d)
    else:
        reconcile.check_category(root, d)
    row.update(path=rel, before=stamp(d))
    opt = peer.opt
    old_plain = None
    ignored = {}
    if not peer.ssh and not peer.bundle:
        source = (peer.root / peer.items[n]).resolve()
        check(
            source != d and source not in d.parents and d not in source.parents,
            "source/destination overlap",
        )
    policy.receiver_guard(n, d, root, row)
    if snapshot:
        old_plain = inventory(d, False) if d.exists() else {}
        e.init(p)
    elif d.exists():
        status = probe(d, allow_dirty=n in opt.commit_local)
        if status[0] == "plain":
            check(n in opt.adopt, "unversioned receiver: inspect and explicitly adopt")
            old_plain = inventory(d, False)
            policy.inspect_files(old_plain)
            e.init(p)
        else:
            check(
                not (d / ".git/worktrees").exists(),
                "linked Git worktrees require manual transfer",
            )
            check(
                not (d / ".git/objects/info/alternates").exists(),
                "non-independent checkout",
            )
            shutil.copytree(d, p, symlinks=True)
            ignored = {
                f: (p / f).read_bytes()
                for f in text(
                    p, "ls-files", "--others", "--ignored", "--exclude-standard", "-z"
                ).split("\0")
                if f
            }
            check(stamp(p) == row["before"], "local changed during staging")
            if status[0] == "dirty":
                policy.inspect_files(inventory(p, False))
                changes = text(
                    p, "status", "--porcelain=v1", "--untracked-files=all"
                ).splitlines()
                check(
                    not any(
                        line[0] != " " and line[1] != " " and not line.startswith("??")
                        for line in changes
                    ),
                    "partial staging or rename: preserve manually",
                )
                row["preserve"] = changes
                git(p, "add", "--all", "--", ".")
                e.save(
                    p,
                    "Preserve explicitly reviewed local skill changes before peer pull",
                )
            probe(p)
    else:
        e.init(p)
    row["local"] = oid(d) if d.exists() and old_plain is None else None
    branched = bool(oid(p, "refs/heads/pull-skill/shared"))
    if branched:
        git(p, "checkout", "-q", "pull-skill/shared")
    prior = (
        old_plain
        if old_plain is not None
        else (e.tree_files(p, "HEAD") if oid(p) else {})
    )
    if n in local:
        check(parsed_header(prior)[0]["name"] == n, "receiver skill identity mismatch")
        check(
            consolidate.record_entry(ignored) is None,
            "ignored consolidation record; review and preserve separately",
        )
    previous = policy.contract(prior, n) if prior else {}
    recorded = continuity.decisions(prior)
    if branched or row.get("preserve"):
        # The shared or freshly preserved tree must not hide a different
        # installed identity or erase a previously committed decision.
        installed = e.tree_files(p, row["local"])
        check(
            parsed_header(installed)[0]["name"] == n, "receiver skill identity mismatch"
        )
        consolidate.check_record(installed, prior)
    if row.get("preserve"):
        original = continuity.decisions(installed)
        continuity.retain(original, {}, recorded)
        recorded = original
    try:
        if opt.committed_source and n == opt.name:
            tip, files, why = reconcile.acquire_commit(peer, n, p, row)
        else:
            tip, files, why = peer.acquire(n, p)
    finally:
        if n in peer.extra_inventory:
            row["outside_git"] = peer.extra_inventory[n]
            if n in peer._extra_pins:
                row["inventory_fingerprint"] = token(peer._extra_pins[n])
    row["source"] = tip or fingerprint(files)
    if opt.from_library and n == opt.name:
        check(n in peer.enclosed and not tip, "expected a scoped library snapshot")
        row["enclosing"] = peer.enclosed[n]
    if peer.bundle:
        row["source_revision"] = peer.rev
    approved = {}
    if tip:
        files = e.tree_files(p, tip)
    if n in opt.review_baseline:
        check(
            tip
            and row["local"]
            and opt.personal_peer
            and not branched
            and not row.get("preserve")
            and not peer.bundle,
            "baseline review requires clean, ordinary existing personal-peer checkouts",
        )
        baseline = e.tree_files(p, row["local"])
        approved = policy.reviewed(n, baseline, files)
        check(
            approved and all((d / f).read_bytes() == baseline[f][1] for f in approved),
            "no exact reviewed baseline; cannot approve new or changed findings",
        )
    if tip:
        policy.history(p, tip, approved)
    policy.inspect_files(files, approved)
    check(
        parsed_header(files)[0]["name"] == n, "directory and declared skill name differ"
    )
    row["links"] = policy.links(files)
    impact = consolidate.impact(files, n, local, layout.managed(root), prior)
    if impact:
        row["consolidation"] = impact
    if n == opt.name and getattr(opt, "adopt_input", None) is not None:
        check(
            snapshot
            and row.get("consolidation", {}).get("matched_input") == opt.adopt_input,
            "adoption needs the exact reviewed original in a files or library receiver",
        )
    if snapshot:
        layout.prepare_files(peer, root, d, p, n, row, files, tip, prior)
        return
    incoming = dict(row["links"])
    resolving = n == opt.name and (opt.reconcile or opt.resolved)
    ordinary = (
        tip
        and row["local"]
        and not branched
        and not peer.bundle
        and (row.get("commit_only") or peer.pins[n][1][1] == "HEAD")
    )
    if resolving:
        check(
            ordinary, "need two independent ordinary Git checkouts for reconciliation"
        )
        if opt.reconcile:
            # Apply native checks to both inputs before retaining a test workspace.
            # The integrated tree is reviewed separately and can't inherit approval.
            policy.assess(prior, n, work, {}, opt.personal_peer, approved)
            policy.assess(files, n, work, row, opt.personal_peer, approved)
            reconcile.workspace(p, n, tip, row, approved)
            return
    if old_plain is not None:
        same = old_plain == files
        if not same and tip:
            bases = text(
                p,
                "log",
                "--fixed-strings",
                "--grep=Pull-Skill-Snapshot:",
                "--format=%H",
                tip,
            ).splitlines()
            same = any(e.tree_files(p, k) == old_plain for k in bases[:100])
        check(
            same, "no exact baseline for local content; preserve and reconcile manually"
        )
        row["adoption"] = "verified matching snapshot"
    if resolving:
        action = reconcile.accept(p, n, tip, row, approved, opt.resolved)
    elif tip:
        try:
            action = e.integrate(p, tip)
        except e.MergeConflict:
            if ordinary and reconcile.ordinary_request(opt):
                row["_conflict_recovery"] = (
                    "Analyze and test here: inspect the named skill with --reconcile; never edit the peer"
                )
            raise
    else:
        snapshot_id = digest((peer.key + "/" + peer.items[n]).encode())
        first_snapshot = not oid(p, "refs/pull-skill/snapshots/" + snapshot_id)
        try:
            action, tip = e.import_snapshot(p, files, snapshot_id, why)
        except e.MergeConflict:
            row["_conflict_recovery"] = (
                "Compare the incoming snapshot and local edits against the last imported snapshot; "
                "resolve privately on the receiver before inspecting again"
            )
            raise
        # Matching HEAD still creates a ref needed for the next snapshot.
        if first_snapshot and action == "IDENTICAL" and not row.get("preserve"):
            action = "BASELINED"
    if row.get("preserve") and action in ("LOCAL_AHEAD", "IDENTICAL"):
        action = "PRESERVED"
    row["behind"] = action == "FAST_FORWARD"
    row["git_action"] = action
    action = include_supplements(p, n, peer, row, ignored, action, branched)
    shared = e.tree_files(p, "HEAD")
    final_notes = continuity.decisions(shared)
    upstream_notes = continuity.decisions(files)
    continuity.retain(recorded, upstream_notes, final_notes)
    if n in opt.document_platform and not final_notes:
        check(
            not branched and n not in opt.review_baseline,
            "document an ordinary shared checkout separately",
        )
        check(
            not opt.known_working_on or shared == files,
            "owner OS evidence requires the exact source bytes and executable modes",
        )
        shared = continuity.document(p, n, shared, known=opt.known_working_on)
        final_notes = continuity.decisions(shared)
        row["before_documentation"] = action
        action = "DOCUMENTED"
    consolidate.check_record(files, shared)
    row["new_decisions"] = continuity.retain(recorded, upstream_notes, final_notes)
    row["transfer"] = {"decisions": list(final_notes.values())}
    required = supplements.check_requirements(shared, row)
    proposed = policy.contract(shared, n)
    incoming_contract = policy.contract(files, n)
    if resolving and incoming_contract:
        # A manual integration must retain both sides' migration history.
        policy.migration(incoming_contract, proposed, {})
    if (
        incoming_contract
        and proposed
        and incoming_contract["contract_revision"] == proposed["contract_revision"]
    ):
        check(incoming_contract == proposed, "contract conflict: same version differs")
    policy.migration(previous, proposed, row)
    if policy.adapt(p, n, row, opt, branched):
        action = "ADAPTED"
    check(e.ancestor(p, tip, "HEAD"), "lost incoming history")
    git(p, "fsck", "--full", "--no-dangling")
    probe(p)
    candidate = e.tree_files(p, "HEAD")
    consolidate.check_record(files, candidate, p)
    if candidate != shared:
        supplements.check_requirements(candidate, row, required)
    for key, contents in ignored.items():
        check(
            key not in candidate
            and (p / key).is_file()
            and (p / key).read_bytes() == contents,
            "ignored path collision; preserve locally",
        )
    check(
        not any(
            Path(key).suffix.lower() in (".py", ".so", ".js", ".sh", ".pyd", ".dylib")
            or (p / key).stat().st_mode & 0o111
            for key in ignored
        ),
        "ignored local executable or module; reconcile first",
    )
    policy.assess(candidate, n, work, row, opt.personal_peer, approved)
    if resolving:
        check(oid(p) == row["resolution"], "resolve adaptations separately")
    if not resolving and action != "MERGED":
        for dep, reltype in incoming.items():
            row["links"].setdefault(dep, reltype)
    row.update(
        action=action,
        tree=text(p, "rev-parse", "HEAD^{tree}"),
        content_equal=text(p, "rev-parse", tip + "^{tree}")
        == text(p, "rev-parse", "HEAD^{tree}"),
    )


def plan(ctx, opt):
    peer, root, _work, local = ctx
    hints = successors(peer)
    rows = {}
    reverse = {}
    unreadable = []
    for key, path in local.items():
        try:
            skill = destination(root, path)
            md = skill / "SKILL.md"
            check(not md.is_symlink(), "linked descriptor")
            for dep in policy.links({"SKILL.md": (False, md.read_bytes())}):
                reverse.setdefault(dep, []).append(key)
        except (Stop, ValueError, AttributeError, TypeError, KeyError, OSError):
            unreadable.append(key)
    todo = sorted(set(peer.items) | set(hints)) if opt.all else [name_ok(opt.name)]
    while todo:
        n = todo.pop(0)
        if n in rows:
            continue
        row = rows[n] = {"consumers": sorted(reverse.get(n, []))}
        if n in hints:
            row.update(
                action="SUCCESSOR_AVAILABLE",
                review_reference=continuity.NOTES,
                successors=hints[n],
                original_present=n in peer.items,
            )
            continue
        if n not in peer.items:
            row.update(action="UNAVAILABLE", local_present=n in local)
            continue
        try:
            installed = destination(root, local[n]) if n in local else None
            with e.receiver_identity(installed):
                prepare(ctx, n, row)
        except Stop as exc:
            if isinstance(exc, policy.Sensitive):
                # A name listed before the content scan may itself be sensitive.
                for key in ("outside_git", "supplements", "required_files"):
                    row.pop(key, None)
            row.update(action="BLOCKED", reason=str(exc))
        except (
            OSError,
            KeyError,
            ValueError,
            AttributeError,
            TypeError,
            RecursionError,
        ) as exc:
            row.update(
                action="BLOCKED", reason="invalid metadata or IO: " + type(exc).__name__
            )
        todo.extend(sorted(row.get("links", {})))
        if row["action"] == "BLOCKED":
            # A later refusal supersedes setup advice from the initial assessment.
            row["recommendation"] = row.pop(
                "_conflict_recovery",
                "Resolve the specific issue and inspect again; do not infer a rewrite",
            )
        row["review_required"] = bool(
            row.get("findings")
            or row.get("consolidation")
            or row.get("library_head")
            # A file delta alone is not a decision. UPDATE_FILES already
            # requires a verified, unchanged receiver and matching source.
            or (row.get("changes") and row["action"] != "UPDATE_FILES")
            or row.get("commit_only")
            or row.get("enclosing")
            or row.get("resolution")
            or row.get("reconciliation")
            or row.get("new_decisions")
            or row.get("transfer", {}).get("decisions")
            or row.get("transfer", {}).get("notes_needed")
            or row.get("transfer", {}).get("signals")
            or row.get("transfer", {}).get("setup_fields")
            or row.get("setup_review")
            or row.get("owner")
            or row.get("scan") not in (None, "safe")
            or row.get("contract")
            or row.get("baseline_receipts")
            or row.get("supplements")
            or row.get("outside_git", {}).get("ignored")
        )
    graph = {n: r.get("links", {}) for n, r in rows.items()}
    for n, row in rows.items():
        concerns = [
            d
            for d in continuity.dependencies(graph, n)
            if rows[d].get("review_required")
            or rows[d]["action"] in ("BLOCKED", "UNAVAILABLE", "SUCCESSOR_AVAILABLE")
        ]
        if concerns:
            row["dependency_review"] = concerns
        if (row.get("tree") or row.get("snapshot")) and any(
            rows[k]["action"] == "UNAVAILABLE" for k in concerns
        ):
            row["runtime"] = "SETUP_PENDING"
    # No similarity score: different names, counts and new skills are not evidence of harm.
    collisions = [
        n
        for n, r in rows.items()
        if n in local
        and r.get("reason", "").startswith(
            ("unrelated histories", "locked by user", "contract conflict")
        )
    ]
    serious = (
        opt.all
        and len(collisions) >= 2
        and 2 * len(collisions) >= len(set(local) & set(peer.items))
    )
    check(
        set(supplements.parse(opt.extra)) <= set(rows),
        "extra requested for a skill outside this plan",
    )
    check(
        set(opt.document_platform) <= set(rows),
        "documentation requested outside this plan",
    )
    result = {
        "source_id": peer.key,
        "trust": "personal" if opt.personal_peer else "community",
        "transport": peer.transport,
        "target": str(root),
        "rows": rows,
        "root": "*" if opt.all else opt.name,
        "unreadable_local": sorted(unreadable),
        "collisions": sorted(collisions),
        "advice": "ADVISE_AGAINST_BLANKET_TRANSFER" if serious else "REVIEW_SELECTION",
    }
    result["id"] = token(result)
    return result


def dependency_scope(rows, selected):
    # Retaining an identical dependency still requires its own dependencies.
    # Visit each satisfied node once, but report every unsatisfied edge.
    skipped = []
    pending = deque(selected)
    seen = set(selected)
    while pending:
        n = pending.popleft()
        for dep, kind in rows[n].get("links", {}).items():
            if dep in seen or (
                kind in ("optional", "related") and not rows[dep].get("behind")
            ):
                continue
            if rows[dep]["action"] == "IDENTICAL":
                seen.add(dep)
                pending.append(dep)
            else:
                skipped.append((n, dep, kind))
    return seen, skipped


def routine_stop(report, opt, scope, skipped):
    """Only the named skill is in scope. A pin checks freshness, not permission."""
    if opt.all:
        return "Choose which skills to install from this library."
    row = report["rows"][opt.name]
    if row["action"] not in {
        "INSTALL",
        "IMPORTED",
        "UPDATE_FILES",
        "FAST_FORWARD",
        "MERGED",
        "IDENTICAL",
        "LOCAL_AHEAD",
    }:
        return row.get("reason") or "Review the proposed action: " + row["action"]
    # Never turn an exception flag or a partial manual selection into consent.
    if any(
        (
            opt.confirm,
            opt.accept_skips,
            opt.extra,
            opt.adopt,
            opt.adopt_input,
            opt.commit_local,
            opt.adapt,
            opt.resolved,
            opt.review_baseline,
            opt.document_platform,
            opt.independent_receiver,
            opt.from_library,
            opt.working_file,
            opt.committed_source,
            opt.allow_http,
        )
    ):
        return "Review the requested exception and select the exact plan."
    if (
        row["layout"] not in ("files", "independent")
        or row["review_required"]
        or row.get("scan") != "safe"
    ):
        return "Review the named skill's ownership, settings or safety findings."
    # Equality cannot prove an unsupported constraint, even on a second edge
    # to an already visited skill. This is a review decision, not a skip.
    for n in scope:
        if "constraint-review" in report["rows"][n].get("links", {}).values():
            return "Review dependency constraints before pulling."
    if row.get("dependency_review") or skipped:
        return "Resolve missing, changed or flagged dependencies before pulling."
    return None


def selection(report, opt):
    """Return the publication list and the names its authorization relies on."""
    rows = report["rows"]
    if opt.approve is None:
        selected = [] if opt.all else [opt.name]
        scope, skipped = dependency_scope(rows, selected)
        reason = routine_stop(report, opt, scope, skipped)
        if reason:
            root = report["rows"].get(opt.name, {})
            blocked = root.get("action") in ("BLOCKED", "UNAVAILABLE")
            report.update(
                status="BLOCKED" if blocked else "DECISION_REQUIRED", reason=reason
            )
            return None
        report.update(skipped_requirements=[], authorization="named_pull")
        return selected, sorted(scope)
    check(opt.approve == report["id"], "plan changed or not approved; inspect again")
    selected = sorted(set(opt.select.split(",")))
    check(
        not opt.independent_receiver or selected == [opt.name],
        "select only the independent receiver skill",
    )
    check(
        selected
        and all(
            n in rows
            and rows[n]["action"]
            not in (
                "BLOCKED",
                "SUCCESSOR_AVAILABLE",
                "UNAVAILABLE",
                "RESOLVE_IN_PRIVATE",
            )
            for n in selected
        ),
        "invalid or blocked selection",
    )
    check(
        opt.all or opt.name in selected,
        "include requested root, or re-inspect by the desired name",
    )
    for n in selected:
        row = rows[n]
        check(
            not (row["review_required"] or row.get("changes")) or n in opt.confirm,
            "review bindings/owner/scan and explicitly confirm " + n,
        )
        if row.get("consolidation"):
            check(
                n in opt.accept_consolidation,
                "review behavior, impact and original skills; explicit --accept-consolidation required",
            )
            if "library" in row["consolidation"]["questions"]:
                check(
                    n in opt.keep_library,
                    "decide enclosing ownership first; --keep-library leaves the parent in place",
                )
    _, skipped = dependency_scope(rows, selected)
    check(
        not skipped or opt.accept_skips,
        "unresolved or older dependencies; review before --accept-skips",
    )
    report["skipped_requirements"] = skipped
    return selected, selected


def store(path, data):
    tmp = path.with_suffix(".tmp")
    with tmp.open("w", encoding="utf8") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def publish(ctx, opt, report, state):
    from agent.skill_utils import iter_skill_index_files
    from tools.skill_manager_tool import _skill_mutation_locks

    peer, root, work, local = ctx
    choice = selection(report, opt)
    if choice is None:
        return
    selected, guarded = choice
    rows = report["rows"]
    base = state / "transactions"
    check(
        not base.is_symlink() and not (state / "lock").is_symlink(),
        "linked transaction state",
    )
    base.mkdir(exist_ok=True)
    with (state / "lock").open("a") as lock, _skill_mutation_locks(guarded):
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for f in base.glob("*/journal.json"):
            check(
                json.loads(f.read_text())["status"] in ("COMMITTED", "ROLLED_BACK"),
                "pending recovery; inspect " + str(f),
            )
        check(catalog(root) == local, "catalog changed; inspect again")
        backup = base / uuid.uuid4().hex
        steps = []
        for n in guarded:
            row = rows[n]
            d = destination(root, row["path"])
            policy.receiver_guard(n, d, root, row)
            # The guard records bundled ownership rather than rejecting it.
            if opt.approve is None:
                check(not row.get("owner"), "receiver ownership changed; inspect again")
            check(row["before"] == stamp(d), "concurrent edit; inspect again")
            if n not in selected:
                # A retained dependency is evidence, never an install candidate.
                layout.recheck(root, d, row, n, opt)
                peer.recheck(n)
                continue
            check(
                not any(
                    other in d.parents or d in other.parents for _, other, _ in steps
                ),
                "overlapping destinations",
            )
            check(
                (d if d.exists() else d.parent if d.parent.exists() else root)
                .stat()
                .st_dev
                == state.stat().st_dev,
                "cross-device install is not recoverable",
            )
            layout.recheck(root, d, row, n, opt)
            if row.get("commit_only"):
                check(
                    reconcile.verify_commit(peer, n) == row["pending_excluded"],
                    "source status changed",
                )
            else:
                peer.recheck(n)
            if row["action"] not in ("IDENTICAL", "LOCAL_AHEAD"):
                steps.append((n, d, stamp(work / n)))
            row["candidate"] = row["snapshot"] if row.get("snapshot") else oid(work / n)
        if not steps and opt.approve is None:
            report.update(selected=selected, status="UNCHANGED")
            return
        backup.mkdir()
        originals = backup / "original"
        displaced_root = backup / "displaced"
        originals.mkdir()
        displaced_root.mkdir()
        log = backup / "journal.json"
        report.update(selected=selected, transaction=str(backup), status="PREPARED")
        for n, _, after in steps:
            rows[n]["after"] = after
        store(log, report)
        attempted = []
        try:
            for n, d, after in steps:
                d.parent.mkdir(parents=True, exist_ok=True)
                check(
                    destination(root, rows[n]["path"]) == d
                    and stamp(d) == rows[n]["before"],
                    "concurrent edit",
                )
                policy.receiver_guard(n, d, root, rows[n])
                layout.recheck(root, d, rows[n], n, opt)
                # A rename can take effect even if interrupted before it returns.
                attempted.append((n, d, after))
                if rows[n]["before"] is not None:
                    d.rename(originals / n)
                check(
                    stamp(originals / n) == rows[n]["before"],
                    "backup changed, keep for review",
                )
                check(
                    not d.exists() and not d.is_symlink(),
                    "destination occupied during publish",
                )
                (work / n).rename(d)
            discovered = {
                md.resolve() for md in iter_skill_index_files(root, "SKILL.md")
            }
            for n in selected:
                row = rows[n]
                d = destination(root, row["path"])
                check(
                    (d / "SKILL.md") in discovered,
                    "Hermes cannot discover installed path",
                )
                if row.get("snapshot"):
                    layout.verify(d, row, root)
                    continue
                probe(d)
                check(
                    oid(d) == row["candidate"]
                    and text(d, "rev-parse", "HEAD^{tree}") == row["tree"],
                    "installed revision changed",
                )
                git(d, "fsck", "--full", "--no-dangling")
                row.update(installed=oid(d), discovered=True)
            for n, d, after in attempted:
                check(stamp(d) == after, "concurrent edit on new installation")
            report["status"] = "COMMITTED"
            store(log, report)
        except BaseException as exc:
            # Never overwrite an editor's newer work, even to "roll back" a batch.
            status = "ROLLED_BACK"
            for n, d, after in reversed(attempted):
                try:
                    before = rows[n]["before"]
                    original = originals / n
                    displaced = displaced_root / n
                    check(
                        destination(root, rows[n]["path"]) == d
                        and not original.is_symlink(),
                        "changed recovery path",
                    )
                    current, saved = stamp(d), stamp(original)
                    if saved is None and current == before:
                        continue  # Interrupted before moving anything.
                    check(saved == before, "changed or missing backup")
                    if current is not None:
                        check(
                            current == after and not (work / n).exists(), "newer edits"
                        )
                        check(
                            not displaced.exists() and not displaced.is_symlink(),
                            "occupied recovery path",
                        )
                        d.rename(displaced)
                        check(stamp(displaced) == after, "candidate changed")
                    if before is not None:
                        check(not d.exists() and not d.is_symlink(), "newer edits")
                        original.rename(d)
                    check(
                        not d.is_symlink() and stamp(d) == before, "failed restoration"
                    )
                except BaseException:  # noqa: BLE001 - preserve every backup even if interrupted twice
                    status = "RECOVERY_REQUIRED"
            report.update(
                status=status,
                failure=str(exc) if isinstance(exc, Stop) else type(exc).__name__,
            )
            store(log, report)
            raise Stop(status + ": " + report["failure"] + "; see " + str(log)) from exc
    return report


def parser():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("op", choices=["inspect", "pull"])
    ap.add_argument("name", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument(
        "--diagnose-enclosing",
        action="store_true",
        help="only diagnose a named skill owned by an enclosing repository",
    )
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--source")
    source.add_argument("--host")
    ap.add_argument("--hermes-home", default="~/.hermes")
    ap.add_argument("--user")
    ap.add_argument("--port", type=int)
    ap.add_argument("--ref", "--branch", default="HEAD")
    ap.add_argument("--subdir")
    ap.add_argument("--allow-http", action="store_true")
    ap.add_argument(
        "--personal-peer",
        action="store_true",
        help="only with explicit owner trust for this local/SSH peer",
    )
    ap.add_argument(
        "--review-baseline",
        action="append",
        default=[],
        metavar="NAME",
        help="personal peers only: compare pinned, already installed fixture/vendor findings",
    )
    ap.add_argument(
        "--layout",
        choices=("auto", "files", "independent"),
        default="auto",
        help="auto keeps existing checkouts and installs new skills as files; independent opts into per-skill Git",
    )
    ap.add_argument("--adopt", action="append", default=[])
    ap.add_argument(
        "--adopt-input",
        metavar="FINGERPRINT",
        help="explicitly adopt one exact, unmodified original into a combined skill (files or shared library)",
    )
    ap.add_argument(
        "--extra",
        action="append",
        default=[],
        metavar="NAME:FILE",
        help="fetch a reviewed additional implementation file outside Git (repeatable)",
    )
    ap.add_argument("--commit-local", action="append", default=[])
    ap.add_argument(
        "--independent-receiver",
        action="store_true",
        help="one separate checkout not tracked by a parent skills repository",
    )
    ap.add_argument(
        "--known-working-on",
        choices=continuity.SYSTEMS,
        help="owner-confirmed development/working OS for a new note, not an automated test result",
    )
    ap.add_argument(
        "--committed-source",
        metavar="FULL_HEAD",
        help="explicit peer commit only; pending source edits excluded",
    )
    ap.add_argument(
        "--from-library",
        metavar="FULL_HEAD",
        help="scoped import from skill within a shared Git library",
    )
    ap.add_argument(
        "--working-file",
        action="append",
        default=[],
        metavar="PATH",
        help="approved literal pending file in the named library skill",
    )
    resolution = ap.add_mutually_exclusive_group()
    resolution.add_argument(
        "--reconcile",
        action="store_true",
        help="prepare an isolated two-parent resolution workspace; inspect only",
    )
    resolution.add_argument(
        "--resolved",
        metavar="PATH",
        help="review and integrate the finished two-parent resolution",
    )
    ap.add_argument(
        "--document-platform",
        action="append",
        metavar="NAME",
        default=[],
        help="add a reviewed static portability note if absent, in a new receiver commit",
    )
    ap.add_argument("--adapt", action="append", default=[])
    ap.add_argument("--confirm", action="append", default=[])
    ap.add_argument(
        "--accept-consolidation",
        action="append",
        default=[],
        metavar="NAME",
        help="after explicit review of combined behavior on this receiver",
    )
    ap.add_argument(
        "--keep-library",
        action="append",
        default=[],
        metavar="NAME",
        help="retain enclosing repository; never convert or remove it",
    )
    ap.add_argument("--accept-skips", action="store_true")
    ap.add_argument("--approve")
    ap.add_argument("--select")
    ap.add_argument(
        "--expect-plan",
        help="require this exact inspection ID for a routine pull; grants no exceptions",
    )
    review = ap.add_mutually_exclusive_group()
    review.add_argument("--review", action="store_true")
    review.add_argument("--work-copy", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    return ap


def main():
    os.umask(0o077)
    opt = parser().parse_args()
    check(bool(opt.name) != opt.all, "supply one skill or --all")
    check((opt.source or opt.host or "").strip(), "--source or --host cannot be blank")
    if opt.approve is not None or opt.select is not None:
        check(opt.approve and opt.select, "supply both --approve ID and --select NAMES")
    if opt.expect_plan is not None:
        check(
            opt.op == "pull" and not opt.all and opt.approve is None,
            "--expect-plan is for a single routine pull",
        )
    if (
        opt.op == "pull"
        and opt.approve is None
        and (opt.review or opt.work_copy or opt.reconcile or opt.diagnose_enclosing)
    ):
        opt.op = "inspect"
    reconcile.validate(opt)
    check(
        opt.adopt_input is None
        or (
            opt.name
            and not opt.all
            and not opt.adopt
            and not opt.diagnose_enclosing
            and not opt.extra
            and not opt.working_file
            and not opt.commit_local
            and not opt.independent_receiver
            and not opt.adapt
            and not opt.resolved
            and not opt.reconcile
            and not opt.document_platform
            and opt.layout != "independent"
            and len(opt.adopt_input) == 64
        ),
        "--adopt-input is a separate one-name file review",
    )
    if opt.accept_consolidation or opt.keep_library:
        check(
            opt.op == "pull"
            and opt.approve
            and set(opt.keep_library)
            <= set(opt.accept_consolidation)
            <= set(opt.select.split(",")),
            "only acknowledge selected consolidations on approved pull",
        )
    check(
        not (opt.layout == "files" and (opt.independent_receiver or opt.adopt)),
        "conflicting receiver layout",
    )
    check(
        not opt.known_working_on or (opt.name and opt.document_platform == [opt.name]),
        "owner OS evidence is for a single named --document-platform only",
    )
    check(
        not opt.diagnose_enclosing or opt.op == "inspect",
        "enclosing diagnosis is inspection only",
    )
    from hermes_constants import get_hermes_home

    home = Path(get_hermes_home()).resolve(strict=True)
    root = home / "skills"
    state = home / "pull-skill"
    check(
        root.is_dir() and not root.is_symlink() and not state.is_symlink(),
        "check active profile skill root",
    )
    state.mkdir(mode=0o700, exist_ok=True)
    check(
        state.stat().st_uid == os.getuid() and state.stat().st_mode & 0o077 == 0,
        "private owner-only state directory required",
    )
    library = (root / ".git").exists() or (root / ".git").is_symlink()
    check(
        not any(
            (p / ".git").exists() or (p / ".git").is_symlink() for p in root.parents
        )
        and (
            not library
            or opt.layout != "independent"
            or opt.independent_receiver
            or opt.diagnose_enclosing
        ),
        "skills root inside enclosing repository; no nested writes",
    )
    with tempfile.TemporaryDirectory(dir=state, prefix="plan-") as tmp:
        work = Path(tmp)
        if opt.diagnose_enclosing:
            if library:
                reconcile.library_admin(root)
            item = continuity.diagnose(opt, work, root)
            report = {
                "diagnostic_only": True,
                "rows": {opt.name: dict(item, action="BLOCKED", review_required=True)},
            }
            report["id"] = token(report)
            print(json.dumps(report, indent=2))
            return
        peer = Peer(opt, work, root)
        if opt.independent_receiver:
            here = catalog(root)
            check(opt.name in here or opt.name in peer.items, "unknown receiver path")
            reconcile.independent(
                root, destination(root, here.get(opt.name) or peer.items[opt.name])
            )
        check(
            not (opt.personal_peer and peer.bundle),
            "personal-peer trust is not for Git-only sources",
        )
        ctx = peer, root, work, catalog(root)
        report = plan(ctx, opt)
        if opt.expect_plan is not None:
            check(opt.expect_plan == report["id"], "plan changed; inspect again")
        if opt.review or opt.work_copy:
            check(opt.op == "inspect", "--review is inspection only")
            out = Path(tempfile.mkdtemp(prefix="review-", dir=state))
            for n, row in report["rows"].items():
                if row.get("snapshot") and row.get("action") != "BLOCKED":
                    layout.verify(work / n, dict(row))
                    shutil.copytree(work / n, out / n)
                elif row.get("tree"):
                    if opt.work_copy:
                        if row.get("mode") in ("adapted", "pseudo-portable"):
                            continue
                        e.init(out / n)
                        t = e.fetch(out / n, str(work / n), "HEAD", oid(work / n))
                        e.integrate(out / n, t)
                        check(
                            text(out / n, "rev-parse", "HEAD^{tree}") == row["tree"],
                            "review tree mismatch",
                        )
                    else:
                        (out / n).mkdir()
                        e.materialize(out / n, e.tree_files(work / n, "HEAD"))
            report["review"] = str(out)
        if opt.op == "pull" and not opt.dry_run:
            publish(ctx, opt, report, state)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (Stop, OSError, ValueError, KeyError) as exc:
        print(
            json.dumps(
                {"error": str(exc) if isinstance(exc, Stop) else type(exc).__name__}
            )
        )
        sys.exit(2)
