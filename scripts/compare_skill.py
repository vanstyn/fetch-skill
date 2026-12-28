"""Read-only comparisons. Nothing in this module publishes or integrates a skill."""

import argparse
import copy
import difflib
import io
import json
import os
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

# The adapter is local. Never import code from the catalog being compared.
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import continuity
import engine as e
import policy
import provision
import sources as s
import supplements
from engine import Stop, check, git, text


def options(build=False):
    parser = argparse.ArgumentParser(
        allow_abbrev=False,
        description="Prepare a private draft or package, never install."
        if build
        else __doc__,
    )
    parser.add_argument(
        "--history",
        action="store_true",
        help="Separate read-only history diagnostics, not the files a pull would receive.",
    )
    if build:
        parser.add_argument(
            "--decisions",
            required=True,
            help="owner-reviewed JSON, see references/consolidation.md",
        )
        parser.add_argument(
            "--draft", help="seal the reviewed draft from this exact comparison"
        )
    parser.add_argument("name", nargs="?")
    parser.add_argument("--all", action="store_true")
    src = parser.add_mutually_exclusive_group(required=True)
    src.add_argument("--source")
    src.add_argument("--host")
    parser.add_argument("--user")
    parser.add_argument("--port", type=int)
    parser.add_argument("--hermes-home", default="~/.hermes")
    parser.add_argument(
        "--ref",
        default="HEAD",
        help="Git URL: one committed snapshot for NAME and all dependencies in that repository scope, as in inspect and pull. With --history: NAME only; dependencies use the default exchange ref.",
    )
    parser.add_argument("--subdir")
    parser.add_argument("--allow-http", action="store_true")
    parser.add_argument("--details", action="store_true")
    parser.add_argument(
        "--source-name",
        help="compare an explicit pair by separate names; no automatic transfer",
    )
    parser.add_argument(
        "--from-library",
        metavar="PEER_HEAD",
        help="read only this committed subtree at the exact enclosing revision",
    )
    parser.add_argument(
        "--local-library", metavar="LOCAL_HEAD", help="pinned local library counterpart"
    )
    parser.add_argument(
        "--personal-peer",
        action="store_true",
        help="explicitly trusted directory source for --from-library",
    )
    parser.add_argument(
        "--diagnose-enclosing",
        action="store_true",
        help="inspect only one enclosed peer descriptor and scoped Git status; never hand off",
    )
    parser.add_argument(
        "--peer-os",
        choices=continuity.SYSTEMS,
        help="operator-supplied peer runtime OS, not a remote probe",
    )
    parser.add_argument(
        "--review",
        action="store_true",
        help="save a private, bounded text diff under profile scratch",
    )
    parser.add_argument("--return-host")
    parser.add_argument("--return-user")
    parser.add_argument("--return-port", type=int)
    parser.add_argument("--return-hermes-home")
    parser.add_argument("--handoff", action="store_true")
    opt = parser.parse_args()
    if build:
        check(
            opt.name
            and opt.source_name
            and opt.decisions
            and opt.draft != ""
            and not opt.review,
            "consolidate requires an exact pair, decisions and no --review",
        )
    opt.compare_empty = (
        True  # Unlike an install, a valid empty peer library is meaningful.
    )
    check(bool(opt.name) != opt.all, "supply NAME or --all")
    check(not opt.all or opt.ref == "HEAD", "--ref requires a named skill, not --all")
    return opt


# Probe already rejected unsafe Git layouts. For dirty ordinary checkouts only,
# compare the committed revision, never the uncommitted files or a private overlay.
DIRTY_TIP = r"""
set -eu
export GIT_OPTIONAL_LOCKS=0 GIT_NO_REPLACE_OBJECTS=1 GIT_TERMINAL_PROMPT=0
cd -P "$1"
git symbolic-ref --quiet HEAD
if git show-ref --verify --quiet refs/heads/pull-skill/shared; then exit 25; else test "$?" -eq 1; fi
git rev-parse --verify 'HEAD^{commit}'
"""


def dirty_tip(peer, n):
    path = peer.root / peer.items[n]
    data = s.shell(DIRTY_TIP, path, ssh=peer.ssh).decode().splitlines()
    check(
        len(data) == 2
        and data[0] != "refs/heads/pull-skill/local"
        and re.fullmatch("[a-f0-9]{40,64}", data[1]),
        "dirty or private adaptation cannot be compared",
    )
    return data[1]


def git_scope(peer, n):
    # Installation-relative names can omit a leading skills/ or a selected subtree.
    return {
        "scope": "committed snapshot",
        "source_revision": peer.rev,
        "ref": peer.exchange_ref,
        "subdir": peer.subs[n],
    }


def snapshot(peer, n, p, *, ref="HEAD"):
    if n not in peer.items:
        return {"state": "ABSENT"}, {}
    # Directory peers select a ref at acquisition. Keep their pins for recheck,
    # but never let the root's selection leak into a dependency or helper probe.
    if not peer.bundle and ref != peer.opt.ref:
        peer = copy.copy(peer)
        peer.opt = SimpleNamespace(**(vars(peer.opt) | {"ref": ref}))
    side = {"path": peer.items[n]}
    if peer.bundle:
        side.update(git_scope(peer, n))
    dirty = False
    try:
        tip, files, _ = peer.acquire(n, p)
    except Stop as exc:
        if peer.bundle or not ("uncommitted" in str(exc) or "unstaged" in str(exc)):
            raise
        check(ref == "HEAD", "dirty checkout: cannot compare explicit --ref")
        path = peer.root / peer.items[n]
        check(
            s.probe(path, peer.ssh, allow_dirty=True)[0] == "dirty",
            "peer changed; repeat",
        )
        url = peer.host + ":" + str(path) if peer.ssh else str(path)
        pin = dirty_tip(peer, n)
        tip = e.fetch(p, url, pin, pin, ssh=peer.sshcmd)
        dirty = True
        check(dirty_tip(peer, n) == tip, "moving peer")
    side["state"] = (
        "DIRTY"
        if dirty
        else "COMMITTED_ONLY"
        if peer.bundle
        else "CLEAN"
        if tip
        else "PLAIN"
    )
    if tip:
        side["tip"] = tip
        files = e.tree_files(p, tip)
        if not peer.bundle:
            head, exchange, _ = (tip, "HEAD", tip) if dirty else peer.pins[n][1]
            side.update(
                installed=head,
                ref=exchange if ref == "HEAD" else ref,
                outside_git=peer.extra_inventory.get(n, {}),
            )
            if ref != "HEAD" and ref != exchange and tip != head:
                side["noncurrent_ref"] = True
    else:
        side["snapshot"] = e.fingerprint(files)
    check(
        not any(policy.sensitive_path(path) for path in files),
        "sensitive package path; review privately",
    )
    fm, _ = s.parsed_header(files)
    check(fm["name"] == n, "directory and skill name disagree")
    side.update(
        version=str(fm.get("version", ""))[:80],
        tree=e.fingerprint(files),
        links=policy.links(files),
    )
    return side, files


def commits(p, rev):
    items = []
    for line in git(
        p, "log", "--no-show-signature", "--max-count=30", "--format=%H%x09%s", rev
    ).stdout.splitlines():
        sha, _, subject = line.partition(b"\t")
        # Subject is untrusted display data. Never put it in a receiving prompt.
        if not re.fullmatch(rb"[a-f0-9]{40,64}", sha):
            continue
        message = subject.decode(errors="replace")[:150]
        if not message.isprintable() or policy.CREDENTIAL_PATTERN.search(subject):
            message = "[private]"
        items.append({"id": sha.decode(), "subject": message})
    return items


def compare(p, left, right, details):
    a, A = left
    b, B = right
    row = {
        "local": a,
        "remote": b,
        "versions_equal": bool(a.get("version"))
        and a.get("version") == b.get("version"),
    }
    row["files"] = {
        f: ("added" if f not in B else "removed" if f not in A else "modified")
        for f in sorted(set(A) | set(B))
        if A.get(f) != B.get(f)
    }
    row["content_equal"] = A == B
    l, r = a.get("tip"), b.get("tip")
    if l and r:
        common = text(p, "merge-base", l, r, ok=(0, 1))
        row["base"] = common or None
        if not common:
            return dict(row, relation="UNRELATED", next="REVIEW_ORIGIN")
        x, y = map(
            int, text(p, "rev-list", "--left-right", "--count", l + "..." + r).split()
        )
        row.update(local_only=x, remote_only=y)
        if details:
            row["commits"] = {
                "local": commits(p, r + ".." + l),
                "remote": commits(p, l + ".." + r),
            }
        if l == r:
            # Selecting an older peer revision is not a private adaptation.
            receiver = r if b.get("noncurrent_ref") else b.get("installed", r)
            different = a.get("installed", l) != receiver
            row["adaptations_differ"] = different
            return dict(
                row,
                relation="ADAPTED_SYNCED" if different else "IDENTICAL",
                next="NONE",
            )
        row["unique_patches"] = list(
            map(
                int,
                text(
                    p,
                    "rev-list",
                    "--no-merges",
                    "--left-right",
                    "--count",
                    "--cherry-pick",
                    l + "..." + r,
                ).split(),
            )
        )
        # A merge may preserve the peer tree exactly. Keep its fast-forward
        # route; only independent history with equal bytes needs reconciliation.
        if A == B and x and y:
            return dict(row, relation="CONTENT_IDENTICAL", next="REVIEW_HISTORY")
        if not y:
            return dict(row, relation="LOCAL_AHEAD", next="REMOTE_PULL")
        if not x:
            return dict(row, relation="REMOTE_AHEAD", next="LOCAL_PULL")
        # Never check out either history. Only attempt a trial after rejecting
        # unsupported git attributes and active filters on both sides and base.
        for files in A, B, e.tree_files(p, common):
            for name, blob in files.items():
                if name.lower().endswith(".gitattributes"):
                    policy._binary_declarations(name, blob[1], files)
        trial = git(
            p, "merge-tree", "--write-tree", "--name-only", "-z", l, r, ok=(0, 1)
        )
        fields = trial.stdout.partition(b"\0\0")[0].split(b"\0")
        if trial.returncode:
            return dict(
                row,
                relation="DIVERGED_CONFLICT",
                next="RESOLVE_LOCALLY_FIRST",
                conflicts=[x.decode(errors="replace") for x in fields[1:] if x],
            )
        return dict(
            row,
            relation="DIVERGED_CLEAN",
            next="RECONCILE_LOCALLY_FIRST",
            trial_tree=fields[0].decode(),
        )
    if not A and not B:
        return dict(row, relation="MISSING_BOTH", next="STOP")
    if not B:
        return dict(row, relation="LOCAL_ONLY", next="REMOTE_PULL")
    if not A:
        return dict(row, relation="REMOTE_ONLY", next="LOCAL_PULL")
    return dict(
        row, relation="UNVERSIONED", next="NONE" if A == B else "REVIEW_BASELINE"
    )


def assess(p, n, left, right, row, work):
    """Estimate exchange readiness separately. Only the actual receiver can authorize it."""
    a, A = left
    b, B = right
    reasons = []
    row["blockers"] = reasons
    row["review"] = []
    contracts = []
    for label, side, files in (("local", a, A), ("remote", b, B)):
        try:
            rule = policy.contract(files, n)
            contracts.append(rule)
            if rule:
                side["contract_revision"] = rule["contract_revision"]
            if files:
                side["transfer"] = continuity.profile(files)
                side["provision"] = provision.plan(files, side["transfer"])
                side["platforms"] = side["transfer"]["declared"]
            if "references/supplements.json" in files:
                manifest = json.loads(files["references/supplements.json"][1])
                required = manifest["required"]
                check(
                    manifest["schema"] == 1 and isinstance(required, list),
                    "invalid supplemental manifest",
                )
                missing = [e.safe_path(x) for x in required if x not in files]
                check(
                    all(supplements._eligible(x) for x in missing),
                    "unavailable or private requirement",
                )
                side["outside_required"] = missing
                if side["outside_required"]:
                    row["review"].append(
                        label + ": required outside-Git files; pin before transfer"
                    )
            if side.get("outside_git", {}).get("ignored"):
                row["review"].append(label + ": ignored files, not included in Git")
        except (Stop, ValueError, TypeError, AttributeError, KeyError, RecursionError):
            reasons.append(label + ": invalid contract or requirements")
    if len(contracts) == 2:
        x, y = contracts
        if x and y and x != y and x["contract_revision"] == y["contract_revision"]:
            reasons.append("contract conflict: same revision differs")
        elif x != y:
            row["review"].append("portability migrations require local review")
    if row["next"] in (
        "LOCAL_PULL",
        "REMOTE_PULL",
        "RECONCILE_LOCALLY_FIRST",
        "RESOLVE_LOCALLY_FIRST",
    ):
        going = row["next"] == "REMOTE_PULL"
        side, source, old = (a, A, B) if going else (b, B, A)
        if going and b.get("noncurrent_ref"):
            reasons.append(
                "selected --ref is not installed; compare HEAD before handoff"
            )
        if side.get("outside_required"):
            reasons.append(
                "required supplement: review the actual working files and re-inspect"
            )
        if row["relation"] == "DIVERGED_CLEAN":
            source = e.tree_files(p, row["trial_tree"])
        approved = (
            policy.reviewed(n, old, B if not going else A)
            if a.get("tip")
            and b.get("tip")
            and row["relation"]
            in ("LOCAL_AHEAD", "REMOTE_AHEAD", "DIVERGED_CLEAN", "DIVERGED_CONFLICT")
            else {}
        )
        receiver = b if going else a
        # The transfer engine cannot review a Git-only source or a managed destination,
        # even when a native adaptation currently has identical shared/local tips.
        if approved and (
            (side["state"] != "CLEAN" and not (side["state"] == "DIRTY" and not going))
            or receiver["state"] != "CLEAN"
            or receiver.get("ref") == s.SHARED
            or receiver.get("installed") != receiver["tip"]
        ):
            reasons.append(
                "baseline review requires a clean directory source and an ordinary clean receiver; review separately"
            )
            approved = {}
        if approved:
            row["baseline_review"] = sorted(approved)
            row["review"].append(
                "existing flagged objects: explicit receiver baseline review required"
            )
        try:
            # A conflicted peer tip is an input, not a proposed replacement.
            # Validate the migration only once there is a resolved tree.
            if (
                len(contracts) == 2
                and not reasons
                and row["relation"] != "DIVERGED_CONFLICT"
            ):
                previous, incoming = reversed(contracts) if going else contracts
                proposed = (
                    policy.contract(source, n)
                    if row["relation"] == "DIVERGED_CLEAN"
                    else incoming
                )
                # Compare full rules at equal revisions before omitting bindings.
                # Only the actual receiver may resolve local Hermes settings.
                for rule in (previous, incoming):
                    if (
                        proposed
                        and rule.get("contract_revision")
                        == proposed["contract_revision"]
                    ):
                        check(
                            rule == proposed, "contract conflict: same revision differs"
                        )
                if previous != proposed:
                    policy.migration(
                        previous, proposed and dict(proposed, bindings=[]), {}
                    )
            if side.get("tip"):
                policy.history(p, side["tip"], approved)
            policy.inspect_files(A if going else B, approved)
            if row["relation"] == "DIVERGED_CLEAN":
                if source != B:
                    policy.inspect_files(source, approved)
                if approved:
                    check(
                        policy.reviewed(n, old, source) == approved,
                        "baseline receipt invalidated by trial merge",
                    )
                row["trial_links"] = policy.links(source)
            # Receiver OS is not necessarily ours. Use the native scanner but
            # never resolve the other profile's private bindings or run skill_view.
            from tools.skills_guard import scan_skill

            with tempfile.TemporaryDirectory(dir=work) as temp:
                package = Path(temp) / n
                package.mkdir()
                e.materialize(package, source)
                verdict = scan_skill(package, source="community")
                row["native_scan"] = verdict.verdict
                if verdict.verdict == "caution":
                    row["review"].append(
                        "Hermes caution: receiver trust review required"
                    )
                for issue in verdict.findings:
                    if (
                        issue.severity == "critical"
                        and approved.get(issue.file, (None, None))[1]
                        != issue.pattern_id
                    ):
                        reasons.append("critical native finding: " + issue.pattern_id)
        except Stop as err:
            reasons.append(str(err))
    if reasons:
        row["next"] = "STOP"


def capability(here, peer, p):
    n = "fetch-skill"
    if peer.bundle or peer.single:
        return {"status": "PROFILE_UNVERIFIED"}
    if n not in here.items:
        return {"status": "LOCAL_HELPER_UNAVAILABLE"}
    if n not in peer.items and peer.ssh and peer.opt.source:
        return {"status": "PROFILE_UNVERIFIED"}
    try:
        # A plain helper outside the named graph must not be read.
        # Probe both checkouts before acquiring either package.
        probes = []
        for library in here, peer:
            if n in library.items:
                path = library.root / library.items[n]
                check(library.ssh or path.resolve() == path, "linked helper directory")
                probes.append(s.probe(path, library.ssh))
        if any(
            ref != "HEAD" or head != tip or not re.fullmatch("[a-f0-9]{40,64}", head)
            for head, ref, tip in probes
        ):
            return {"status": "REVIEW_HELPER"}
        # Pin the observed HEADs. An explicit Git revision makes acquire refuse
        # a directory that became plain after the probe, before inventory/tar.
        e.init(p)
        a, A = snapshot(here, n, p, ref=probes[0][0])
        check(
            a["state"] == "CLEAN"
            and a["installed"] == a["tip"] == probes[0][0]
            and all(
                k in A
                for k in (
                    "scripts/launch.py",
                    "scripts/child_env.py",
                    "scripts/layout.py",
                    "scripts/compare_skill.py",
                    "scripts/pull_skill.py",
                    "scripts/file_compare.py",
                    "scripts/file_merge.py",
                    "scripts/file_peer.py",
                    "scripts/skill_delta.py",
                    "scripts/hermes_api.py",
                    "scripts/engine.py",
                    "scripts/reconcile.py",
                    "scripts/handoff.py",
                    "scripts/provision.py",
                    "scripts/enclosed.py",
                    "scripts/continuity.py",
                    "scripts/policy.py",
                    "scripts/sources.py",
                    "scripts/supplements.py",
                )
            ),
            "local helper not ready",
        )
        out = {k: a[k] for k in ("tip", "tree", "path", "version")}
        if n not in peer.items:
            # A bootstrap is an installation even outside the named graph.
            absent = ({"state": "ABSENT"}, {})
            candidate = compare(p, (a, A), absent, False)
            assess(p, n, (a, A), absent, candidate, p.parent)
            if candidate["blockers"]:
                return dict(out, status="REVIEW_HELPER", blockers=candidate["blockers"])
            return dict(out, status="BOOTSTRAP")
        b, _ = snapshot(peer, n, p, ref=probes[1][0])
        if (
            b["state"] != "CLEAN"
            or b["installed"] != b["tip"]
            or b["tip"] != probes[1][0]
        ):
            return dict(out, status="REVIEW_HELPER")
        state = (
            "MATCHING"
            if a["tip"] == b["tip"]
            else ("OLDER" if e.ancestor(p, b["tip"], a["tip"]) else "DIFFERENT")
        )
        return dict(out, status=state, receiver=b["tip"], receiver_version=b["version"])
    except (Stop, ValueError, KeyError, TypeError, AttributeError, OSError):
        return {"status": "REVIEW_HELPER"}


def review(row, A, B, scratch, n):
    if row.get("blockers") or not row.get("files"):
        return
    # Peer -> here, independent of which side will receive an update. Omit large,
    # opaque, sensitive and binary content; do not activate any diff/text drivers.
    parts = []
    left = 1024 * 1024
    for f in row["files"]:
        old = B.get(f, (False, b""))
        new = A.get(f, (False, b""))
        try:
            policy.inspect_files({f: old})
            policy.inspect_files({f: new})
            check(max(len(old[1]), len(new[1])) <= 128000, "large")
            lines = []
            for _, raw in (old, new):
                check(b"\0" not in raw, "binary")
                block = list(io.StringIO(raw.decode()))
                check(
                    len(block) < 3000 and all(len(x) < 3000 for x in block), "oversize"
                )
                lines.append(block)
            before = "peer/" + f if f in B else "/dev/null"
            after = "here/" + f if f in A else "/dev/null"
            patch = "".join(
                line
                if line.endswith("\n")
                else line + "\n\\ No newline at end of file\n"
                for line in difflib.unified_diff(*lines, before, after)
            )
            if not patch and (f not in B or f not in A):
                patch = f"--- {before}\n+++ {after}\n(empty file)\n"
            if old[0] != new[0]:
                patch += f"\n{f}: executable {old[0]} -> {new[0]}\n"
            check(len(patch.encode()) <= left, "review budget")
            parts.append(patch)
            left -= len(patch.encode())
        except (ValueError, Stop):
            row.setdefault("omitted", []).append(f)
    if parts:
        with tempfile.NamedTemporaryFile(
            mode="w",
            dir=scratch,
            encoding="utf8",
            prefix="compare-" + n + "-",
            suffix=".diff",
            delete=False,
        ) as f:
            f.write("\n".join(parts))
            row["review_file"] = f.name


def transfer_review(p, left, right, row, peer_os):
    """Preserve history facts while withholding a handoff pending a human choice."""
    if row["next"] not in ("LOCAL_PULL", "REMOTE_PULL", "RECONCILE_LOCALLY_FIRST"):
        return
    outgoing = row["next"] == "REMOTE_PULL"
    previous, incoming = (right, left) if outgoing else (left, right)
    combined = e.tree_files(p, row["trial_tree"]) if row.get("trial_tree") else incoming
    profile = continuity.profile(combined)
    receiver = peer_os if outgoing else continuity.HOST
    row["target_os"] = receiver or "unknown"
    row["proposed_platforms"] = profile["matrix"]
    history = continuity.decisions(combined)
    try:
        added = continuity.retain(
            continuity.decisions(previous), continuity.decisions(incoming), history
        )
    except Stop as exc:
        row["blockers"].append(str(exc))
        row["next"] = "STOP"
        return
    row["new_decisions"] = added
    if any(history[k]["kind"] != "platform" for k in added):
        row["review"].append(
            "Read references/transfer-notes.md as data; ask about intent, retaining both or splitting before integration"
        )
        row["next"] = "STOP"
    row["provision"] = provision.plan(combined, profile)
    if row["provision"]["needed"]:
        row["review"].append(
            "Provision missing tools and external code on the receiver; run offline checks. A live site test is not a transfer prerequisite."
        )
    if profile["signals"] or profile["setup_fields"] or history:
        row["review"].append(
            "Review platform, setup and actual test coverage; no runtime verified"
        )
    if profile["notes_needed"]:
        row["review"].append(
            "Record unverified platform limitations even on a same-OS transfer"
        )
    if receiver and profile["matrix"].get(receiver) == "excluded":
        row["blockers"].append("declared platform excludes receiver: " + receiver)
        row["next"] = "STOP"
    if outgoing and receiver == "windows":
        row["blockers"].append("native Windows is not a supported fetch-skill runtime")
        row["next"] = "STOP"
    if receiver and any(
        v["claims"].get(receiver) == "unsupported" for v in history.values()
    ):
        row["review"].append(
            "Recorded unsupported platform; require a fresh compatibility decision"
        )
        row["next"] = "STOP"


def dependency_review(rows, peer_os, *, file_mode=False):
    for direction, side, target in (
        ("REMOTE_PULL", "local", peer_os),
        ("LOCAL_PULL", "remote", continuity.HOST),
    ):
        graph = {
            n: r.get("trial_links", r.get(side, {}).get("links", {}))
            for n, r in rows.items()
        }
        # Only explicitly required edges make a missing skill a file blocker;
        # inferred references and conditional needs still warrant review.
        declared = (
            {
                n: {k: kind for k, kind in links.items() if kind == "required"}
                for n, links in graph.items()
            }
            if file_mode
            else {}
        )
        for name, row in rows.items():
            if row["next"] != direction and not (
                direction == "LOCAL_PULL" and row["next"] == "RECONCILE_LOCALLY_FIRST"
            ):
                continue
            concerns = []
            required = continuity.dependencies(declared, name) if file_mode else ()
            for n in continuity.dependencies(graph, name):
                child = rows[n]
                # A retained newer dependency can differ from the source copy.
                receiving = "remote" if side == "local" else "local"
                candidate = (
                    child.get(side, {})
                    if child["next"] == direction
                    else child.get(receiving, {})
                )
                env = candidate.get("transfer", {})
                uncertain = child["next"] not in ("NONE", direction) or not env
                excluded = env.get("matrix", {}).get(target) == "excluded" or any(
                    decision["claims"].get(target) == "unsupported"
                    for decision in env.get("decisions", [])
                )
                if (
                    uncertain
                    or excluded
                    or env.get("notes_needed")
                    or env.get("signals")
                    or env.get("decisions")
                    or env.get("setup_fields")
                ):
                    concerns.append(n)
                if child["relation"] == "MISSING_BOTH":
                    if n in required:
                        row["next"] = "STOP"
                    row["review"].append(
                        "Locate and provision required skill separately; keep pending until reviewed: "
                        + n
                    )
                elif uncertain or excluded:
                    row["next"] = "STOP"
                    row["review"].append("Resolve required dependency first: " + n)
            if concerns:
                row["dependency_review"] = concerns


def local_work(row, name):
    """A hold on receiver instructions does not end local engineering work."""
    a, b = row.get("local", {}), row.get("remote", {})
    diverged = row["relation"] in ("DIVERGED_CONFLICT", "DIVERGED_CLEAN")
    dirty_update = b.get("state") == "DIRTY" and row["relation"] in (
        "REMOTE_AHEAD",
        "REMOTE_ONLY",
    )
    if not (diverged or dirty_update) or not b.get("tip"):
        return
    # Reconciliation needs both committed inputs on this host, even when a
    # clean merge changes the declaration or pending work already set STOP.
    if diverged:
        row["target_os"] = continuity.HOST
        excluded = [
            label
            for label, side in (("local", a), ("remote", b))
            if side.get("transfer", {}).get("matrix", {}).get(continuity.HOST)
            == "excluded"
        ]
        if excluded:
            row["next"] = "STOP"
            row["blockers"].extend(
                f"{label}: declared platform excludes local receiver: {continuity.HOST}"
                for label in excluded
            )
            row["local_work"] = (
                "Preserve both tips and pending edits. Review platform declarations "
                "and choose a receiver supported by both sides before integrating."
            )
            return
    if (
        a.get("state") not in ("CLEAN", "ABSENT")
        or a.get("ref") == s.SHARED
        or b.get("ref") == s.SHARED
        or b.get("noncurrent_ref")
        or b.get("state") not in ("CLEAN", "DIRTY")
    ):
        row["local_work"] = (
            "Preserve local work and identify the two ordinary committed tips before integration."
        )
        return
    if row.get("blockers"):
        row["local_work"] = (
            "Resolve the named safety or contract issue first; do not choose one side wholesale."
        )
        return
    row["local_work"] = (
        "History evidence only. Compare working files before a native transfer."
        + (
            " With owner approval, review both deltas and test a private synthesis."
            if diverged
            else ""
        )
        + (
            " Pending work was excluded from this committed snapshot " + b["tip"] + "."
            if b["state"] == "DIRTY"
            else ""
        )
        + (
            " Historical exceptions require separate safety review; no native bypass."
            if row.get("baseline_review")
            else ""
        )
    )


def report(opt):
    import consolidate
    import layout
    from hermes_constants import get_hermes_home

    for module, name in (
        (policy, "sensitive_path"),
        (policy, "reviewed"),
        (policy, "migration"),
        (supplements, "_eligible"),
        (s, "probe"),
        (s, "successors"),
        (continuity, "profile"),
        (provision, "plan"),
    ):
        check(
            callable(getattr(module, name, None)),
            f"incompatible fetch-skill: missing {module.__name__}.{name}",
        )
    home = Path(get_hermes_home()).resolve(strict=True)
    root = home / "skills"
    check(root.is_dir() and not root.is_symlink(), "check active profile")
    scratch = home / "cache/scratch"
    import hermes_api

    hermes_api.check_workspace(scratch)
    scratch.mkdir(parents=True, exist_ok=True, mode=0o700)
    with tempfile.TemporaryDirectory(prefix="compare-", dir=scratch) as d:
        work = Path(d)
        if not opt.history:
            import file_compare

            return file_compare.report(opt, work, home)
        if getattr(opt, "source_name", None) is not None:
            return consolidate.pair(opt, work, root)
        check(
            not any(
                getattr(opt, k, None) is not None
                for k in ("from_library", "local_library")
            )
            and not getattr(opt, "personal_peer", False),
            "paired library review requires --source-name",
        )
        if opt.diagnose_enclosing:
            item = continuity.diagnose(opt, work, root)
            result = {
                "rows": {opt.name: dict(item, relation="UNKNOWN", next="STOP")},
                "counts": {"UNKNOWN": 1},
                "diagnostic_only": True,
            }
            if opt.handoff:
                result["handoff"] = (
                    "STOP: history diagnosis only. Inspect the working directory for a file transfer, without fetching its parent."
                )
            return result
        peer = s.Peer(opt, work, root)
        check(
            not peer.bundle or getattr(peer, "exchange_ref", None),
            "incompatible fetch-skill: missing Git-only exchange_ref",
        )
        here = s.Peer(
            SimpleNamespace(
                source=str(root),
                all=opt.all,
                host=None,
                subdir=None,
                ref="HEAD",
                extra=[],
                compare_empty=True,
            ),
            work,
            work,
        )
        lh = s.successors(here)
        rh = s.successors(peer)
        names = (
            sorted(set(here.items) | set(peer.items) | set(lh) | set(rh))
            if opt.all
            else [s.name_ok(opt.name)]
        )
        rows = {}
        signals = {}
        for n in names:
            if n in rows:
                continue
            try:
                # Git-only catalogs are pinned at discovery, not acquisition.
                # After the named root, use a fresh HEAD catalog for its graph.
                if n != opt.name and peer.bundle and peer.opt.ref != "HEAD":
                    defaults = SimpleNamespace(**(vars(opt) | {"ref": "HEAD"}))
                    head = s.Peer(defaults, work / ".default", root)
                    rh = s.successors(head)
                    peer = head
                if n in lh or n in rh:
                    rows[n] = {
                        "relation": "SUCCESSOR_AVAILABLE",
                        "review_reference": continuity.NOTES,
                        "next": "REVIEW_SUCCESSOR",
                        "local_successors": lh.get(n, []),
                        "remote_successors": rh.get(n, []),
                        "local_original": n in here.items,
                        "remote_original": n in peer.items,
                    }
                    continue
                p = work / n
                e.init(p)
                first = snapshot(here, n, p)
                second = snapshot(peer, n, p, ref=opt.ref if n == opt.name else "HEAD")
                rows[n] = compare(p, first, second, opt.details)
                assess(p, n, first, second, rows[n], work)
                links = (
                    set(first[0].get("links", {}))
                    | set(second[0].get("links", {}))
                    | set(rows[n].get("trial_links", {}))
                )
                names.extend(sorted(links - set(rows)))
                if "DIRTY" in (first[0]["state"], second[0]["state"]):
                    rows[n].update(
                        next="STOP",
                        reason="uncommitted work: committed comparison only",
                    )
                for side in here, peer:
                    if n in side.pins:
                        side.recheck(n)
                if opt.review:
                    review(rows[n], first[1], second[1], scratch, n)
                transfer_review(p, first[1], second[1], rows[n], opt.peer_os)
                row = rows[n]
                if (
                    opt.all
                    and not row["blockers"]
                    and row["relation"] in {"LOCAL_ONLY", "REMOTE_ONLY"}
                ):
                    signals[n] = consolidate.signatures(
                        p, *(first if first[1] else second)
                    )
                outgoing = consolidate.impact(first[1], n, peer.items, False)
                incoming = consolidate.impact(
                    second[1], n, here.items, layout.managed(root)
                )
                if first[1].get(consolidate.RECORD) != second[1].get(
                    consolidate.RECORD
                ):
                    if row["relation"] == "LOCAL_AHEAD":
                        impact = outgoing
                    elif row["relation"] == "REMOTE_AHEAD":
                        impact = incoming
                    else:
                        impact = incoming or outgoing
                    row["next"] = "STOP"
                    if impact:
                        row["consolidation"] = impact
                        row["reason"] = (
                            "review the consolidation record and ask this receiver; no automatic handoff"
                        )
                    else:
                        row["reason"] = (
                            "consolidation record removed; preserve decisions"
                        )
                local_work(rows[n], n)
            except Stop as exc:
                rows[n] = {
                    "relation": "UNPROMOTED_CHANGES"
                    if "UNPROMOTED" in str(exc)
                    else "UNKNOWN",
                    "next": "STOP",
                    "reason": str(exc),
                }
            except (
                OSError,
                ValueError,
                KeyError,
                TypeError,
                AttributeError,
                RecursionError,
            ) as exc:
                rows[n] = {
                    "relation": "UNKNOWN",
                    "next": "STOP",
                    "reason": type(exc).__name__,
                }
        for n, row in rows.items():
            for which in ("local", "remote"):
                row[which + "_consumers"] = sorted(
                    k for k, v in rows.items() if n in v.get(which, {}).get("links", {})
                )
        matches = consolidate.possible(signals, rows)
        dependency_review(rows, opt.peer_os)
        out = {
            "local": str(root),
            "local_os": continuity.HOST,
            "peer_os": opt.peer_os or "unknown",
            "requested_ref": opt.ref,
            "counts": dict(Counter(r["relation"] for r in rows.values())),
            "transport": peer.transport,
            "rows": rows,
            "peer_library": str(getattr(peer, "root", "")),
            "helper": capability(here, peer, work / ".capability"),
        }
        if opt.all:
            out["possible_matches"] = matches
        if opt.handoff:
            import handoff

            out["handoff"] = handoff.render(out, opt, home)
        return out


if __name__ == "__main__":
    os.umask(0o077)
    try:
        print(json.dumps(report(options()), indent=2))
    except (
        Stop,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OSError,
        RecursionError,
    ) as exc:
        print(
            json.dumps(
                {"error": str(exc) if isinstance(exc, Stop) else type(exc).__name__}
            )
        )
        sys.exit(2)
