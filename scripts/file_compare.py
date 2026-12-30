"""Compare actual working files; a source pathname is not an installed tool call."""

from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import compare_skill as comparison
import consolidate
import continuity
import engine as e
import file_peer
import policy
import pull_skill
import supplements
from sources import name_ok, parsed_header, register

READ_ERRORS = (
    e.Stop,
    ValueError,
    TypeError,
    KeyError,
    OSError,
    AttributeError,
    RecursionError,
)


def source_info(peer):
    info = {"transport": peer.transport}
    if peer.agent:
        info["source_agent"] = peer.agent
    if peer.bundle:
        info.update(requested_ref=peer.opt.ref, source_revision=peer.rev)
    return info


def side(name, files, peer=None):
    if not files:
        return {"name": name, "state": "MISSING"}, {}
    pull_skill.validate_package(name, files)
    header, _ = parsed_header(files)
    info = {
        "name": name,
        "state": "FILES",
        "scope": "working files",
        "tree": e.fingerprint(files),
        "version": str(header.get("version", ""))[:80],
        "links": policy.links(files),
        "transfer": continuity.profile(files),
    }
    supplements.check_requirements(files, info)
    if peer is not None and peer.bundle:
        info.update(comparison.git_scope(peer, name), state="COMMITTED_ONLY")
    return info, files


def local_dir(name):
    from tools.skills_tool import locate_skill, skill_search_dirs

    error, d, _ = locate_skill(name, None, skill_search_dirs()[0])
    e.check(
        not error and d is not None and d.resolve() == d,
        "cannot identify one ordinary installed skill",
    )
    return d


def local_files(name, local):
    return pull_skill.current(name, local_dir(name)) if name in local else {}


def return_directory(name, base):
    """Verify a named return route using only the sending catalog's metadata."""
    try:
        directory = local_dir(name)
        # Never enumerate an unrelated home supplied as a return address.
        if Path(base) / "skills" not in directory.parents[:2]:
            return None
        root, _, paths = file_peer._catalog(base, "home")
        items = {}
        for path in paths:
            register(items, path)
        if name in items and (Path(root) / items[name]).samefile(directory):
            return directory
    except READ_ERRORS:
        pass
    return None


def pair(opt, peer, work, home, local):
    a, b = name_ok(opt.name), name_ok(opt.source_name)
    e.check(
        a in local and b in peer.items and not opt.handoff,
        "compare one existing pair without a handoff",
    )
    left = side(a, local_files(a, local))
    right = side(b, peer.files(b), peer)
    row = comparison.compare(None, left, right, opt.details)
    for n, files in [(a, left[1]), (b, right[1])]:
        consolidate.read_record(files, n)
        policy.assess(files, n, work, {})
    pull_skill.check_revocation(peer, right[1], work)
    result = {
        "rows": {a: row},
        **source_info(peer),
        "lineage": "NO_BASELINE",
        "blockers": [],
    }

    def recheck(_):
        e.check(
            local_files(a, pull_skill.installed_names()) == left[1],
            "receiver changed; compare again",
        )

    peer.recheck(b)
    recheck(a)
    if (
        not peer.ssh
        and not peer.bundle
        and (peer.root / peer.items[b]).samefile(local_dir(a))
    ):
        e.check(row["content_equal"], "shared installation changed; compare again")
        e.check(
            not getattr(opt, "decisions", None),
            "cannot consolidate a shared installation",
        )
        row.update(relation="SHARED_INSTALLATION", next="NONE")
        return result
    row.update(next="DECISION_REQUIRED")
    result["comparison"] = consolidate.digest(
        [str(home), peer.key, peer.items[b], left[0], right[0]]
    )
    result["questions"] = {
        "operation": ["keep separate", "combine", "cancel"],
        "behavior": "Compare defaults, permissions, integrations and tests. Ask about each difference.",
        "name": list(dict.fromkeys([a, b])) + ["new name"],
        "originals": ["retain", "review retirement separately", "cancel"],
        "impact": "Review shared files, consumers, bindings, setup and rollback before any change.",
    }
    if opt.review:
        comparison.review(row, left[1], right[1], work.parent, a)
    if getattr(opt, "decisions", None):
        here = SimpleNamespace(opt=opt, items=local, recheck=recheck)
        return consolidate.assemble(
            opt, result, row, here, peer, left, right, None, work, home / "skills"
        )
    return result


def report(opt, work, home):
    e.check(
        (opt.source or opt.host or "").strip(), "--source or --host cannot be blank"
    )
    e.check(
        not (
            opt.local_library
            or opt.from_library
            or opt.diagnose_enclosing
            or opt.personal_peer
            or opt.allow_http
        ),
        "working files only; remove history/trust options",
    )
    if opt.source_name:
        e.check(opt.name and not opt.all, "compare one named skill pair")
        source = SimpleNamespace(**(vars(opt) | {"name": opt.source_name}))
    else:
        source = opt
    # Reuse one URL catalog and its pinned revision for the entire graph.
    peer = file_peer.Peer(source, work, home / "skills")
    local = pull_skill.installed_names()
    if opt.source_name:
        return pair(opt, peer, work, home, local)
    hints = peer.notices()
    pending = (
        sorted(local | set(peer.items) | set(hints)) if opt.all else [name_ok(opt.name)]
    )
    rows = {}
    signals = {}
    while pending:
        n = pending.pop(0)
        if n in rows:
            continue
        if n in hints:
            rows[n] = {
                "relation": "SUCCESSOR_AVAILABLE",
                "next": "STOP",
                "successors": hints[n],
            }
            continue
        try:
            name_ok(n)
            left = side(n, local_files(n, local))
            right = side(n, peer.files(n) if n in peer.items else {}, peer)
            if right[1]:
                pull_skill.check_revocation(peer, right[1], work)
                peer.recheck(n)
            row = comparison.compare(None, left, right, opt.details)
            row.update(blockers=[], review=[])
            if left[1] and right[1]:
                row["relation"] = "IDENTICAL" if row["content_equal"] else "DIFFERENT"
                row["next"] = "NONE" if row["content_equal"] else "REVIEW_FILES"
                if peer.agent and peer.shared(n, local_dir(n)):
                    e.check(
                        row["content_equal"],
                        "shared installation changed; compare again",
                    )
                    row["relation"] = "SHARED_INSTALLATION"
            if opt.all and bool(left[1]) != bool(right[1]):
                signals[n] = consolidate.signatures(None, *(left if left[1] else right))
            if right[1]:
                impact = consolidate.impact(right[1], n, local, False, left[1])
                if impact:
                    row["consolidation"] = impact
            comparison.transfer_review(None, left[1], right[1], row, opt.peer_os)
            if opt.review:
                comparison.review(row, left[1], right[1], work.parent, n)
            for record in (left[0], right[0]):
                pending.extend(sorted(record.get("links", {})))
            rows[n] = row
        except READ_ERRORS as exc:
            rows[n] = {
                "relation": "UNKNOWN",
                "next": "STOP",
                "reason": str(exc) if isinstance(exc, e.Stop) else type(exc).__name__,
            }
    # A later dependency's SSH read can race an edit to an earlier row.
    # Recheck after the entire acquisition, including previously absent skills.
    visible = pull_skill.installed_names()
    for n, row in rows.items():
        if "local" not in row:
            continue
        try:
            current = local_files(n, visible)
            if (e.fingerprint(current) if current else None) == row["local"].get(
                "tree"
            ):
                continue
        except READ_ERRORS:
            pass  # No longer readable: discard the stale result too.
        rows[n] = {
            "relation": "UNKNOWN",
            "next": "STOP",
            "reason": "receiver changed or unavailable; compare again",
        }
    for n, row in rows.items():
        for which in ("local", "remote"):
            row[which + "_consumers"] = sorted(
                k for k, v in rows.items() if n in v.get(which, {}).get("links", {})
            )
    comparison.dependency_review(rows, opt.peer_os, file_mode=True)
    out = {
        **source_info(peer),
        "rows": rows,
        "counts": dict(Counter(r["relation"] for r in rows.values())),
        "local_os": continuity.HOST,
        "peer_os": opt.peer_os or "unknown",
    }
    if opt.all:
        out["possible_matches"] = consolidate.possible(signals, rows)
    if opt.handoff:
        import shlex

        from handoff import route

        if peer.agent and not peer.ssh:
            from agent_source import local_handoff

            out["handoff"] = (
                "STOP: select one local skill that differs and verify its profile."
            )
            if (
                opt.name
                and rows[opt.name]["relation"] in ("LOCAL_ONLY", "DIFFERENT")
                and rows[opt.name]["next"] != "STOP"
                and (directory := return_directory(opt.name, home)) is not None
            ):
                out["handoff"] = local_handoff(opt, home, directory)
            return out
        origin = route(opt, home)
        out["handoff"] = (
            "STOP: select one safe, local skill and supply a verified --return-host."
        )
        if (
            origin
            and opt.name
            and not peer.bundle
            and rows[opt.name]["relation"] in ("LOCAL_ONLY", "DIFFERENT")
            and rows[opt.name]["next"] != "STOP"
        ):
            _, _, base, flags = origin
            receiver = "the receiving agent"
            if peer.agent:
                if return_directory(opt.name, base) is None:
                    out["handoff"] = (
                        "STOP: verify the return profile lists this exact skill directory unambiguously."
                    )
                    return out
                receiver += f" {peer.agent}"
            out["handoff"] = (
                f"On {receiver}, use fetch-skill to compare {opt.name} {shlex.join(flags)}. Verify source, trust, profile, and any shared directory before asking to pull. No reverse connection was tested."
            )
    return out
