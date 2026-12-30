"""Plan a file delta and submit it to the receiver's Hermes skill manager."""

import argparse
import json
import os
import sys
import tempfile
from collections import deque
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import agent_source
import consolidate
import continuity
import engine as e
import file_merge
import file_peer
import hermes_api
import policy
import skill_delta
import supplements
from engine import Stop, check, digest, fingerprint
from sources import name_ok, parsed_header


def token(obj):
    return digest(json.dumps(obj, sort_keys=True, ensure_ascii=True).encode())


@dataclass
class Change:
    directory: Path
    category: str | None
    before: dict
    after: dict
    baseline: dict
    key: str
    operations: list


def validate_package(name, files):
    from hermes_cli.skill_catalog import provenance

    policy.inspect_files(files)
    check(
        not any(provenance._is_catalog_marker(path) for path in files),
        "reserved provider metadata; use the owning catalog",
    )
    check(
        parsed_header(files)[0]["name"] == name,
        "directory and declared skill name differ",
    )


def check_revocation(peer, files, work):
    from tools import skill_revocation
    from tools.skills_guard import content_hash

    source = peer.bundle or ""
    if source.lower().startswith("git@github.com:"):
        source = source.split(":", 1)[1]
    try:
        with tempfile.TemporaryDirectory(dir=work) as temp:
            e.materialize(Path(temp), files)
            skill_revocation.refuse_install(
                source, content_hash=content_hash(Path(temp))
            )
    except skill_revocation.SkillRevoked as exc:
        raise Stop("Hermes revoked the source or its content") from exc


def current(name, directory):
    """Use the unrendered file form. Inventory preserves binary data and modes."""
    if not directory.exists():
        return {}
    files = file_peer.inventory(directory)
    if files:
        validate_package(name, files)
        hermes_api.read(name, directory, "SKILL.md")
    return files


def private_state(home):
    # No world-readable snapshots, symlinks or receiver metadata inside a skill.
    path = home / "pull-skill" / "native-v1"
    for item in (path.parent, path):
        check(not item.is_symlink(), "linked transfer state")
        item.mkdir(mode=0o700, exist_ok=True)
        st = item.stat()
        check(
            st.st_uid == os.getuid() and st.st_mode & 0o077 == 0,
            "private owner-only state directory required",
        )
    return path


def installed_names():
    from tools.skills_tool import find_all_skills

    return {row["name"] for row in find_all_skills()}


def consumers():
    """Inspect visible descriptor links only. Never activate sibling skills."""
    from tools.skills_tool import _skill_catalog

    reverse = {}
    unreadable = []
    for item in _skill_catalog():
        key = item.get("load_name")
        if not key:
            continue
        try:
            md = item["path"]
            check(
                md.name == "SKILL.md"
                and md.resolve() == md
                and md.is_file()
                and md.stat().st_nlink == 1
                and md.stat().st_size <= e.MAX_SIZE,
                "unavailable descriptor",
            )
            for dep in policy.links({"SKILL.md": (False, md.read_bytes())}):
                reverse.setdefault(dep, []).append(key)
        except (
            Stop,
            ValueError,
            AttributeError,
            TypeError,
            KeyError,
            OSError,
            RecursionError,
        ):
            unreadable.append(key)
    return reverse, sorted(unreadable)


def prepare(peer, state, work, n, row, local):
    rel = peer.items[n]
    category = rel.rpartition("/")[0] or None
    d = hermes_api.resolve(n, category)
    shared = peer.shared(n, d)
    if peer.agent and not shared:
        agent_source.check_target(
            state.parent.parent, d, None if peer.ssh else peer.root.parent
        )
    if not peer.ssh and not peer.bundle and not shared:
        source = (peer.root / rel).resolve()
        check(
            source != d and source not in d.parents and d not in source.parents,
            "source/destination overlap",
        )
    check(
        not state.is_relative_to(d) and not d.is_relative_to(state),
        "transfer state overlaps target",
    )
    incoming = peer.files(n)
    validate_package(n, incoming)
    # A missing or unrepresentable contract must not turn a private adapter
    # into an apparently ordinary skill. Validate the original rules first.
    policy.contract(incoming, n)
    check_revocation(peer, incoming, work)
    before = current(n, d)
    check(
        not shared or before and before == incoming,
        "shared installation changed; inspect again",
    )
    if not d.is_relative_to(state.parent.parent / "skills"):
        row["owner"] = "external or custom creation directory; review shared impact"
    # URL discovery strips a leading skills/ from the installation path.
    # Never reuse a receipt from another subtree or an old path-blind key.
    source_key = [peer.key, peer.subs[n]] if peer.bundle else peer.key
    key = token([source_key, rel, str(d), n])
    base = file_merge.load(state, key, d)
    row.update(
        path=str(d),
        installation=file_merge.identity(d),
        source_path=(peer.subs[n] or ".") if peer.bundle else rel,
        layout="native",
        source=fingerprint(incoming),
        before=fingerprint(before) if before else None,
        base=fingerprint(base) if base is not None else None,
    )
    # Incoming unsupported differences are evidence, not conflicts, and must
    # never share an atomic batch with core mutations. Keep local-only paths
    # unless a previous import proves the peer actually deleted them.
    proposal = dict(incoming)
    for path, value in before.items():
        if path not in (base or {}):
            proposal.setdefault(path, value)
    e.validate({**before, **proposal})
    warn, projected = skill_delta.project(n, category, before, proposal)
    skipped = {w["path"] for w in warn}
    merged, conflicts = file_merge.reconcile(
        base if before else None, before, projected
    )
    if conflicts:
        # First contact has no direction evidence. Permit only a reviewed,
        # pinned decision for each conflicting path, never an implicit overwrite.
        row["conflicts"] = conflicts
        row["action"] = "DECISION_REQUIRED"
        row["reason"] = (
            "Compare both versions and choose how to reconcile conflicting files."
        )
        for path in conflicts:
            if path in projected:
                merged[path] = projected[path]
            else:
                merged.pop(path, None)
    operations, more, after = skill_delta.build(n, category, before, merged)
    check(not more, "unrepresentable merged change; review separately")
    validate_package(n, after)
    skill_delta.check_controls(incoming, after)
    # Re-check against the *merged* instructions: even purely local edits can
    # introduce a dependency on an omitted or now deleted runtime file.
    if warn:
        skill_delta.check_skips(warn, after)
        row["warnings"] = warn
    # If both sides deleted a runtime file, only the receipt still names it.
    known = before.keys() | incoming.keys() | (base or {}).keys()
    missing = known - after.keys() - skipped
    if missing:
        skill_delta.check_skips([{"path": p} for p in missing], after)
    row["changes"] = {
        f: ("added" if f not in before else "removed" if f not in after else "modified")
        for f in sorted(set(before) | set(after))
        if before.get(f) != after.get(f)
    }
    row.update(
        snapshot=fingerprint(after),
        content_equal=after == incoming,
        operations=len(operations),
        behind=bool(before and operations),
        links=policy.links(after),
    )
    if not conflicts:
        row["action"] = (
            ("INSTALL" if not before else "UPDATE_FILES")
            if operations
            else ("IDENTICAL" if before == incoming else "RETAINED")
        )
    if shared:
        check(not operations and after == before, "cannot modify a shared installation")
        row["action"] = "SHARED_INSTALLATION"
    # Required control files and behavior decisions must survive the projection.
    impact = consolidate.impact(incoming, n, local, False, before)
    if impact and before != incoming:
        row["consolidation"] = impact
    consolidate.check_record(incoming, after)
    required = supplements.check_requirements(incoming, row)
    check(
        not skipped.intersection(required),
        "required supporting change cannot be transferred",
    )
    supplements.check_requirements(after, row, required)
    row["new_decisions"] = continuity.retain(
        continuity.decisions(before),
        continuity.decisions(incoming),
        continuity.decisions(after),
    )
    policy.migration(
        policy.contract(before, n) if before else {}, policy.contract(after, n), row
    )
    check(
        not operations or row.get("mode") not in ("adapted", "pseudo-portable"),
        "private adapters require separate review; share a generalized skill instead",
    )
    if operations:
        check_revocation(peer, after, work)
        policy.assess(after, n, work, row)
        check(row["scan"] == "safe", "Hermes scan requires separate review")
        frontmatter, body = parsed_header(after)
        hermes_api.check_eligibility(frontmatter)
        check(
            not policy.inline_commands(body),
            "inline shell requires separate trust review",
        )
        # Revalidate changed text through Hermes, including removals. Unchanged
        # extras never produce a tool write, warning or an extra history entry.
        for path in row["changes"]:
            if path in before and path != "SKILL.md":
                hermes_api.read(n, d, path)
    # A receipt represents the source, not a peer's skipped material or the
    # receiver's locally merged bytes. Never let it authorize an extra deletion.
    # Identical by coincidence is not prior transfer authority. Remember only
    # paths actually applied through this mechanism, or tracked by an earlier pull.
    adopted = set(row["changes"]) | (set(base or {}) if before else set())
    baseline = {
        path: value
        for path, value in incoming.items()
        if path in adopted and path not in skipped
    }
    return Change(d, category, before, after, baseline, key, operations)


def plan(peer, state, work):
    opt = peer.opt
    local = installed_names()
    hints = peer.notices()
    reverse, unreadable = consumers()
    rows = {}
    changes = {}
    todo = sorted(set(peer.items) | set(hints)) if opt.all else [name_ok(opt.name)]
    while todo:
        n = todo.pop(0)
        if n in rows:
            continue
        row = rows[n] = {"consumers": sorted(reverse.get(n, []))}
        if n in hints:
            row.update(
                action="SUCCESSOR_AVAILABLE",
                successors=hints[n],
                review_reference=continuity.NOTES,
            )
            continue
        if n not in peer.items:
            row.update(action="UNAVAILABLE", local_present=n in local)
            continue
        try:
            changes[n] = prepare(peer, state, work, n, row, local)
        except Stop as exc:
            if isinstance(exc, policy.Sensitive):
                row.clear()
            row.update(action="BLOCKED", reason=str(exc))
        except (
            ValueError,
            OSError,
            TypeError,
            KeyError,
            AttributeError,
            RecursionError,
        ) as exc:
            row.update(
                action="BLOCKED", reason="invalid metadata or IO: " + type(exc).__name__
            )
        todo.extend(sorted(row.get("links", {})))
        if row["action"] == "BLOCKED":
            row["recommendation"] = (
                "Resolve the specific issue and inspect again; do not infer a rewrite"
            )
        row["review_required"] = bool(
            row.get("operations")
            and (
                any(
                    row.get(k)
                    for k in (
                        "conflicts",
                        "consolidation",
                        "new_decisions",
                        "findings",
                        "setup_review",
                        "owner",
                        "contract",
                    )
                )
                or any(
                    row.get("transfer", {}).get(k)
                    for k in ("notes_needed", "signals", "setup_fields", "decisions")
                )
            )
        )
    graph = {n: r.get("links", {}) for n, r in rows.items()}
    for n, row in rows.items():
        concerns = sorted(
            d
            for d in continuity.dependencies(graph, n)
            if rows[d].get("review_required")
            or rows[d]["action"] in ("BLOCKED", "UNAVAILABLE", "SUCCESSOR_AVAILABLE")
        )
        if concerns:
            row["dependency_review"] = concerns
    report = {
        "source_id": peer.key,
        "transport": peer.transport,
        "rows": rows,
        "root": opt.name or "*",
        "target": str(state.parent.parent),
    }
    collisions = sorted(
        n
        for n, r in rows.items()
        if n in local and r["action"] in ("DECISION_REQUIRED", "BLOCKED")
    )
    serious = (
        opt.all
        and len(collisions) >= 2
        and 2 * len(collisions) >= len(local & set(peer.items))
    )
    report.update(
        collisions=collisions,
        unreadable_local=unreadable,
        advice="ADVISE_AGAINST_BLANKET_TRANSFER" if serious else "REVIEW_SELECTION",
    )
    if peer.agent:
        report["source_agent"] = peer.agent
    if peer.bundle:
        report["source_revision"] = peer.rev
    report["id"] = token(report)
    return report, changes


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
            if rows[dep]["action"] in ("IDENTICAL", "SHARED_INSTALLATION"):
                seen.add(dep)
                pending.append(dep)
            else:
                skipped.append((n, dep, kind))
    return seen, skipped


def selection(report, opt):
    rows = report["rows"]
    if opt.approve is None:
        if opt.all:
            report.update(
                status="DECISION_REQUIRED", reason="Choose the requested skills first."
            )
            return None
        row = rows[opt.name]
        if row["action"] in ("BLOCKED", "UNAVAILABLE"):
            report.update(
                status="BLOCKED", reason=row.get("reason", "Source unavailable")
            )
            return None
        check(not opt.take_source, "--take-source requires reviewed selection")
        selected = [opt.name]
        scope, skips = dependency_scope(rows, selected)
        reason = None
        if any("constraint-review" in rows[k].get("links", {}).values() for k in scope):
            reason = "Review dependency constraints."
        elif skips or row.get("dependency_review"):
            reason = "Resolve missing, changed or flagged dependencies before pulling."
        elif (
            row["action"] in ("SUCCESSOR_AVAILABLE", "DECISION_REQUIRED")
            or row.get("review_required")
            or opt.confirm
            or opt.accept_skips
            or opt.accept_consolidation
        ):
            reason = row.get(
                "reason", "Review ownership, behavior or setup before applying."
            )
        if reason:
            report.update(status="DECISION_REQUIRED", reason=reason)
            return None
        report.update(authorization="named_pull", skipped_requirements=[])
    else:
        check(
            opt.approve == report["id"], "plan changed or not approved; inspect again"
        )
        selected = sorted(set(opt.select.split(",")))
        check(
            selected
            and all(
                n in rows
                and rows[n]["action"]
                in (
                    "INSTALL",
                    "UPDATE_FILES",
                    "IDENTICAL",
                    "SHARED_INSTALLATION",
                    "RETAINED",
                    "DECISION_REQUIRED",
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
                not (
                    row.get("review_required")
                    or (row.get("before") and row.get("changes"))
                )
                or n in opt.confirm,
                "review and explicitly confirm " + n,
            )
            check(
                not row.get("conflicts") or n in opt.take_source,
                "review conflicts before choosing --take-source " + n,
            )
            check(
                not row.get("consolidation") or n in opt.accept_consolidation,
                "review the behavior and impact; explicit --accept-consolidation required",
            )
        check(
            set(opt.take_source) == {n for n in selected if rows[n].get("conflicts")},
            "unexpected source selection",
        )
        scope, skips = dependency_scope(rows, selected)
        check(
            not skips or opt.accept_skips,
            "unresolved dependencies; review before --accept-skips",
        )
        report["skipped_requirements"] = skips
    return selected, sorted(scope)


def publish(peer, state, work, report, changes):
    from tools.skill_manager_batch import _BATCH_MAX_OPS
    from tools.skill_manager_tool import _skill_mutation_locks

    choice = selection(report, peer.opt)
    if choice is None:
        return
    selected, guarded = choice
    rows = report["rows"]
    report["selected"] = selected
    operations = [op for n in selected for op in changes[n].operations]
    partial = any(rows[n].get("warnings") for n in selected)
    if len(operations) > _BATCH_MAX_OPS:
        report.update(
            status="BLOCKED",
            reason=f"Plan needs {len(operations)} operations. Hermes supports {_BATCH_MAX_OPS} in one atomic batch; no partial install attempted.",
        )
        return
    # Keep the native, re-entrant receiver locks across revalidation and the
    # real dispatcher call, including dependencies that are retained unchanged.
    with _skill_mutation_locks(guarded):
        # An editor need not honor Hermes locks. Finish *all* slow peer reads
        # before revalidating any receiver, including retained dependencies.
        for n in guarded:
            peer.recheck(n)
        for n in guarded:
            item = changes[n]
            if item.operations:
                check_revocation(peer, item.after, work)
            # A warm catalog can outlive app availability, even for identical helpers.
            hermes_api.check_eligibility(parsed_header(item.after)[0])
        for n in guarded:
            item = changes[n]
            row = rows[n]
            check(
                hermes_api.resolve(n, item.category) == item.directory,
                "receiver changed; inspect again",
            )
            check(
                file_merge.identity(item.directory) == row["installation"]
                and current(n, item.directory) == item.before,
                "concurrent edit; inspect again",
            )
            receipt = file_merge.load(state, item.key, item.directory)
            check(
                (fingerprint(receipt) if receipt is not None else None) == row["base"],
                "concurrent receipt; inspect again",
            )
            if row.get("required_config"):
                check(
                    policy.binding_fingerprint(row["required_config"])
                    == row["binding_fingerprint"],
                    "local configuration changed; inspect again",
                )
        if not operations:
            report["status"] = "PARTIAL" if partial else "UNCHANGED"
            return
        try:
            outcome = hermes_api.dispatch(operations)
            if outcome["status"] == "PENDING":
                report.update(outcome)
                return
            check(outcome["status"] == "APPLIED", "unrecognized native response")
            for n in selected:
                item = changes[n]
                check(
                    hermes_api.resolve(n, item.category) == item.directory,
                    "unexpected native destination",
                )
                actual = current(n, item.directory)
                check(
                    actual == item.after,
                    "installed content differs from the reviewed plan",
                )
                rows[n].update(installed_snapshot=fingerprint(actual), discovered=True)
            for n in selected:
                item = changes[n]
                if item.operations:
                    file_merge.save(state, item.key, item.baseline, item.directory)
            report["status"] = "PARTIAL" if partial else "COMMITTED"
        except Exception as exc:  # noqa: BLE001 - even an unexpected post-write failure is not safe to retry
            # A post-call hook or verification may have failed *after* a real
            # write. Never replay, clean up or attempt a filesystem restore.
            report.update(
                status="UNVERIFIED",
                reason="Inspect the actual receiver before retrying: "
                + (str(exc) if isinstance(exc, Stop) else type(exc).__name__),
            )
            try:
                if all(
                    current(n, changes[n].directory) == changes[n].before
                    for n in selected
                ):
                    report["status"] = "BLOCKED"
            except (
                Stop,
                OSError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                RecursionError,
            ):
                report["verification"] = "receiver unreadable"


def parser():
    ap = argparse.ArgumentParser(allow_abbrev=False, description=__doc__)
    ap.add_argument("op", choices=["inspect", "pull"])
    ap.add_argument("name", nargs="?")
    ap.add_argument("--all", action="store_true")
    agent_source.arguments(ap)
    ap.add_argument(
        "--ref",
        "--branch",
        default="HEAD",
        help="Git URL: one committed snapshot for the selected skills and all dependencies in that repository scope.",
    )
    ap.add_argument("--subdir")
    ap.add_argument(
        "--layout",
        choices=["auto", "files"],
        default="auto",
        help="Compatibility spelling; only Hermes-native writes are supported.",
    )
    ap.add_argument("--confirm", action="append", default=[])
    ap.add_argument(
        "--take-source",
        action="append",
        default=[],
        metavar="NAME",
        help="Choose incoming versions for all listed conflicts in this approved skill only.",
    )
    ap.add_argument("--accept-consolidation", action="append", default=[])
    ap.add_argument("--accept-skips", action="store_true")
    ap.add_argument("--approve")
    ap.add_argument("--select")
    ap.add_argument("--expect-plan", help="Check freshness; does not grant exceptions.")
    review = ap.add_mutually_exclusive_group()
    review.add_argument("--review", action="store_true")
    review.add_argument("--work-copy", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.set_defaults(
        allow_http=False,
        from_library=None,
        diagnose_enclosing=False,
        extra=[],
        compare_empty=False,
    )
    return ap


def main():
    from hermes_constants import get_hermes_home

    os.umask(0o077)
    opt = parser().parse_args()
    agent_source.resolve(opt)
    check(bool(opt.name) != opt.all, "supply one skill or --all")
    check((opt.source or opt.host or "").strip(), "--source or --host cannot be blank")
    if opt.approve is not None or opt.select is not None:
        check(
            opt.approve and opt.select and opt.op == "pull",
            "supply both --approve ID and --select NAMES",
        )
    if opt.expect_plan is not None:
        check(
            opt.op == "pull" and not opt.all and opt.approve is None,
            "--expect-plan is for a single routine pull",
        )
    check(not opt.all or opt.ref == "HEAD", "--ref requires one skill")
    home = Path(get_hermes_home()).resolve(strict=True)
    hermes_api.check_workspace(home / "pull-skill")
    state = private_state(home)
    with tempfile.TemporaryDirectory(dir=state, prefix="plan-") as tmp:
        work = Path(tmp)
        peer = file_peer.Peer(opt, work, home / "skills")
        report, changes = plan(peer, state, work)
        if opt.expect_plan is not None:
            check(opt.expect_plan == report["id"], "plan changed; inspect again")
        if opt.review or opt.work_copy:
            out = Path(tempfile.mkdtemp(dir=state, prefix="review-"))
            for n, item in changes.items():
                folder = out / n
                folder.mkdir(mode=0o700)
                e.materialize(folder, item.after)
            report["review"] = str(out)
        elif opt.op == "pull" and not opt.dry_run:
            publish(peer, state, work, report, changes)
        print(json.dumps(report, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (
        Stop,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RecursionError,
        ImportError,
    ) as exc:
        print(
            json.dumps(
                {"error": str(exc) if isinstance(exc, Stop) else type(exc).__name__}
            )
        )
        sys.exit(2)
