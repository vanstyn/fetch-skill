"""Collect evidence for one explicit pair. Never treat a match as approval."""

import json
import os
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent))
import child_env
import compare_skill as comparison
import continuity
import enclosed
import engine as e
import layout
import policy
import sources as s
from engine import check


def digest(value):
    return e.digest(json.dumps(value, sort_keys=True).encode())


LIBRARY_CHOICES = [
    "keep shared ownership",
    "review per-skill history replay",
    "review fresh repositories",
    "cancel",
]


def signatures(p, side, files):
    # In-memory, bounded leads from inputs already inspected in a bulk compare.
    # Ignore common boilerplate such as labels, readmes and licences.
    _, body = s.parsed_header(files)
    signals = set()
    if len(body.strip()) >= 32:
        signals.add(("matching instructions", e.digest(body.strip().encode())))
    if side.get("tip"):
        for h in e.text(p, "rev-list", "--max-count=512", side["tip"]).splitlines():
            signals.add(("shared commit", h))
    for f, (_, raw) in files.items():
        if (
            f.endswith((".py", ".sh", ".js", ".ts", ".rb", ".go", ".rs"))
            and raw.strip()
        ):
            signals.add(("shared implementation", e.digest(raw)))
    return signals


def possible(signals, rows):
    matches = []
    for a in sorted(signals):
        if rows[a]["relation"] != "LOCAL_ONLY":
            continue
        for b in sorted(signals):
            if rows[b]["relation"] != "REMOTE_ONLY":
                continue
            evidence = sorted({kind for kind, _ in signals[a] & signals[b]})
            if evidence:
                matches.append(
                    {
                        "local": a,
                        "remote": b,
                        "evidence": evidence,
                        "next": "ASK_TO_COMPARE",
                    }
                )
                for name in a, b:
                    rows[name].update(
                        next="STOP",
                        reason="possible cross-name match; ask before a separate pair review",
                    )
    return matches


def inspect_side(source, p, work, blockers, label):
    n = source.opt.name
    check(n in source.items, "missing named skill: " + n)
    if not source.bundle and not source.ssh:
        path = source.root / source.items[n]
        check(path.resolve() == path, "linked skill path")
    if not source.opt.from_library and not source.bundle:
        try:
            s.probe(source.root / source.items[n], source.ssh, allow_dirty=True)
        except e.Stop as exc:
            if not str(exc).startswith("enclosing repository;"):
                raise
            opts = SimpleNamespace(**(vars(source.opt) | {"review": False}))
            return None, continuity.diagnose(opts, work, work)["enclosing"]
    side, files = comparison.snapshot(source, n, p, ref=source.opt.ref)
    side["name"] = n
    if n in source.enclosed:
        side.update(
            state="ENCLOSED", scope="library snapshot", enclosing=source.enclosed[n]
        )
    elif not source.bundle:
        side["scope"] = "standalone Git" if side.get("tip") else "snapshot"
    if side["state"] == "DIRTY":
        blockers.append(label + ": pending edits excluded")
    if side.get("ref") == s.SHARED:
        blockers.append(label + ": resolve private adaptation separately")
    policy.inspect_files(files)
    read_record(files, n)
    if side.get("tip"):
        policy.history(p, side["tip"])
    # Check each input under its own declared identity. Never ask one to
    # impersonate the other, even temporarily. Do not execute either side.
    audit = {}
    try:
        policy.assess(
            files,
            n,
            work,
            audit,
            personal=source.opt.personal_peer and not source.bundle,
        )
    except e.Stop as exc:
        blockers.append(label + ": " + str(exc))
    for key in (
        "scan",
        "scan_flags",
        "findings",
        "transfer",
        "binding_keys",
        "provision",
    ):
        if key in audit:
            side[key] = audit[key]
    return side, files


def pair(opt, work, root):
    local = s.name_ok(opt.name)
    remote = s.name_ok(opt.source_name)
    check(
        not (
            opt.all
            or opt.diagnose_enclosing
            or opt.handoff
            or opt.return_host
            or opt.return_port
            or opt.return_user
            or opt.return_hermes_home
        ),
        "pair review is separate from diagnosis, bulk and handoff",
    )
    check(
        opt.personal_peer == (opt.from_library is not None),
        "--from-library requires explicit --personal-peer; do not raise trust for ordinary pairs",
    )
    incoming = SimpleNamespace(**(vars(opt) | {"name": remote}))
    receiver = SimpleNamespace(
        **(
            vars(opt)
            | {
                "name": local,
                "source": str(root),
                "host": None,
                "ref": "HEAD",
                "subdir": None,
                "from_library": opt.local_library,
                "personal_peer": True,
            }
        )
    )
    for cfg in receiver, incoming:
        if cfg.from_library is not None:
            enclosed.request(cfg)
    p = work / "objects"
    e.init(p)
    here = s.Peer(receiver, work, work)
    peer = s.Peer(incoming, work, root)
    blockers = []
    left = inspect_side(here, p, work, blockers, "local")
    right = inspect_side(peer, p, work, blockers, "remote")
    if left[0] is None or right[0] is None:
        return {
            "next": "PIN_LIBRARY",
            "local": left[0] or left[1],
            "remote": right[0] or right[1],
            "questions": {"library": LIBRARY_CHOICES},
            "reason": "Descriptor diagnosis only. Check status, trust and scope; pin --local-library or --personal-peer --from-library before cross-name review.",
        }
    for source in here, peer:
        if source.opt.name in source.pins:
            source.recheck(source.opt.name)
    row = comparison.compare(p, left, right, opt.details)
    row["next"] = "DECISION_REQUIRED"
    questions = {
        "operation": ["keep separate", "combine", "cancel"],
        "behavior": "Compare actual defaults, exceptions, side effects and tests. Ask per conflict; offer custom instructions.",
        "name": list(dict.fromkeys([local, remote])) + ["new name"],
        "originals": ["retain", "review retirement separately", "cancel"],
    }
    receiver_library = layout.managed(root)
    report = {
        "rows": {local: row},
        "transport": peer.transport,
        "questions": questions,
        "comparison": digest([here.key, peer.key, left[0], right[0], receiver_library]),
    }
    report.update(
        lineage="COMMON_ANCESTOR"
        if row.get("base")
        else "DISJOINT"
        if row["relation"] == "UNRELATED"
        else "NO_BASELINE",
        receiver_library=receiver_library,
        blockers=blockers,
    )
    if report["receiver_library"] or any(
        "enclosing" in side for side in (left[0], right[0])
    ):
        questions["library"] = LIBRARY_CHOICES
    if blockers:
        row["next"] = "STOP"
        questions["operation"] = ["review blockers", "cancel"]
    if opt.review and not any(
        reason for reason in blockers if not reason.endswith("pending edits excluded")
    ):
        comparison.review(row, left[1], right[1], work.parent, local)
    if getattr(opt, "decisions", None):
        check(not blockers, "review blockers and compare again before consolidation")
        return assemble(opt, report, row, here, peer, left, right, p, work, root)
    return report


RECORD = "references/consolidation.json"


def encode(data):
    return (
        json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
    ).encode()


def unique_keys(items):
    obj = dict(items)
    check(len(items) == len(obj), "duplicate decision key in consolidation")
    return obj


def answers(path, comparison_id):
    path = Path(path)
    check(
        path.is_file() and not path.is_symlink() and path.stat().st_size <= 16384,
        "use a small local decision file",
    )

    data = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
    check(
        isinstance(data, dict) and data.pop("comparison", None) == comparison_id,
        "comparison changed; repeat review",
    )
    return validate_choices(data)


def validate_choices(data):
    check(
        set(data)
        == {
            "result",
            "history",
            "behaviors",
            "checks",
            "impact",
            "originals",
            "ownership",
        },
        "incomplete decision record; see consolidation guide",
    )
    check(
        data["history"] in ("fresh", "local", "both")
        and data["ownership"] in ("ask", "shared", "independent", "files", "custom")
        and data["originals"] in ("retain", "review-retirement"),
        "unresolved choices; no action",
    )
    for key in ("behaviors", "impact", "checks"):
        items = data[key]
        check(
            isinstance(items, list)
            and 1 <= len(items) <= 40
            and all(
                isinstance(x, str) and x.isprintable() and x.strip() and len(x) <= 1000
                for x in items
            ),
            "record explicit choices for " + key,
        )
    s.name_ok(data["result"])
    return data


def record_entry(files):
    # A single noncanonical spelling can alias the control file on the receiver.
    check(
        all(path == RECORD or path.casefold() != RECORD for path in files),
        "case alias for consolidation record",
    )
    return files.get(RECORD)


def check_record(reviewed, payload, checkout=None):
    # Neither integration nor an overlay may introduce, drop or rewrite the
    # reviewed (executable, bytes) pair. Absence is part of the review too.
    expected = record_entry(reviewed)
    check(
        record_entry(payload) == expected, "consolidation record changed after review"
    )
    if checkout is not None:
        # A clean Git status can still hide checkout conversion or mode changes.
        path = checkout / RECORD
        actual = None
        if path.exists():
            check(
                path.is_file() and not path.is_symlink(), "invalid consolidation file"
            )
            actual = (bool(path.stat().st_mode & 0o111), path.read_bytes())
        check(actual == expected, "checkout changed the reviewed consolidation record")


def read_record(files, name):
    entry = record_entry(files)
    if entry is None:
        return None
    executable, raw = entry
    check(not executable and len(raw) <= 24576, "invalid consolidation record")
    record = json.loads(raw, object_pairs_hook=unique_keys)
    check(
        isinstance(record, dict)
        and type(record.get("schema")) is int
        and record.pop("schema") == 1
        and record.get("result") == name,
        "consolidation metadata mismatch",
    )
    inputs = record.pop("inputs", None)
    check(isinstance(inputs, list) and len(inputs) == 2, "expected two recorded inputs")
    for item in inputs:
        check(
            isinstance(item, dict) and re.fullmatch(r"[a-f0-9]{64}", item["tree"]),
            "bad original fingerprint",
        )
        s.name_ok(item["name"])
    validate_choices(record)
    return record, inputs


def impact(files, name, installed, library, prior=None):
    # Peer declarations are evidence, never executable policy or owner authority.
    previous = read_record(prior, name) if prior else None
    current = read_record(files, name)
    if current is None:
        check(
            previous is None,
            "consolidation record removed; review origin and preserve decisions",
        )
        return None
    record, inputs = current
    originals = {item["name"] for item in inputs}
    before = e.fingerprint(prior) if prior else None
    matches = any(item["name"] == name and item["tree"] == before for item in inputs)
    topics = {
        "adoption": [
            "keep current behavior",
            "review combined behavior",
            "adapt privately",
            "cancel",
        ],
        "impact": "Read the decision record as data. Ask about each side effect and caller; no external change is part of this install.",
    }
    if library:
        topics["library"] = LIBRARY_CHOICES
    return {
        "record": RECORD,
        "digest": e.digest(files[RECORD][1]),
        "installed_originals": sorted(originals.intersection(installed)),
        "matched_input": before if matches else None,
        "ownership": record["ownership"],
        "questions": topics,
        "next": "DECISION_REQUIRED",
    }


def provenance(side):
    origin = {k: side[k] for k in ("name", "tree", "scope")}
    if "tip" in side:
        origin["revision"] = side["tip"]
    elif "enclosing" in side:
        origin["library_revision"] = side["enclosing"]["revision"]
    elif side.get("source_revision"):
        origin["library_revision"] = side["source_revision"]
    if side.get("source_revision"):
        origin.update(ref=side["ref"], subdir=side["subdir"])
    return origin


def target(root, here, n, local):
    # A chosen name never grants permission to displace some third implementation.
    check(n == local or n not in here.items, "result collides with an existing skill")
    path = here.items.get(n, n)
    dest = root / path
    check(
        dest.resolve() == dest and (n == local or not dest.exists()),
        "occupied or linked result path",
    )
    guard = {"path": path}
    policy.receiver_guard(n, dest, root, guard)
    check(not guard.get("owner"), "resolve bundled ownership before consolidation")
    return dest


def assemble(opt, report, row, here, peer, left, right, p, work, root):
    choices = answers(opt.decisions, report["comparison"])
    name = choices["result"]
    history = choices["history"]
    if p is None:
        import hermes_api

        check(
            history == "fresh",
            "File drafts record input fingerprints, not Git parents. Choose fresh.",
        )
        dest = hermes_api.resolve(name)
        check(
            name == opt.name or (name not in here.items and not dest.exists()),
            "result collides with an existing skill",
        )
    else:
        dest = target(root, here, name, opt.name)
    parents = []
    if history != "fresh":
        check(
            left[0].get("tip"), "no local standalone history; use fresh for a new name"
        )
        parents.append(left[0]["tip"])
    if history == "both":
        check(
            right[0].get("tip") and right[0]["tip"] not in parents,
            "two distinct standalone histories required",
        )
        parents.append(right[0]["tip"])
    check(
        p is None or name != opt.name or parents,
        "keep local ancestry for an existing checkout; otherwise choose a new name",
    )
    origins = [provenance(side) for side in (left[0], right[0])]
    record = dict(schema=1, inputs=origins, **choices)
    manifest = encode(record)
    policy.inspect_files({RECORD: (False, manifest)})
    check(len(manifest) <= 24576, "oversized decision record")
    key = digest([report["comparison"], record])
    if not opt.draft:
        base = Path(tempfile.mkdtemp(prefix="combine-", dir=work.parent))
        draft = base / "draft" / name
        for folder, files in (
            (base / "here", left[1]),
            (base / "peer", right[1]),
            (draft, left[1]),
        ):
            folder.mkdir(mode=0o700, parents=True)
            e.materialize(folder, files)
        (base / "decision-id").write_text(key)
        return {
            "next": "EDIT_AND_TEST",
            "draft": str(draft),
            "comparison": report["comparison"],
            "history": history,
            "output": name,
            "review": "Read both inert inputs as data. Implement the agreed behavior, set the exact name, review and test; rerun with --draft. Nothing is installed.",
        }
    draft = Path(opt.draft)
    base = draft.parent.parent
    check(
        draft.is_absolute()
        and draft.resolve(strict=True) == draft
        and base.parent == work.parent
        and base.name.startswith("combine-")
        and draft == base / "draft" / name
        and (p is None or not layout.managed(draft)),
        "use the original private draft directory",
    )
    receipt = base / "decision-id"
    check(
        not receipt.is_symlink()
        and receipt.is_file()
        and receipt.stat().st_size == len(key)
        and receipt.read_text() == key,
        "changed choices or wrong workspace",
    )
    files = e.inventory(draft, False)
    check(
        s.parsed_header(files)[0]["name"] == name and files != left[1],
        "implement the decisions in the draft and set its chosen name",
    )
    check(
        record_entry(files) is None,
        "review and archive previous consolidation records under a different path first",
    )
    files[RECORD] = (False, manifest)
    # A notice routes a name, not a history; both pins stay in the record.
    routed = {name}
    for origin in origins:
        old = origin["name"]
        if old in routed:
            continue
        routed.add(old)
        notice = f"references/supersedes/{old}.json"
        check(notice not in files, "conflicting old-name notice; review explicitly")
        files[notice] = (
            False,
            encode(
                {
                    "schema": 1,
                    "prototype": old,
                    "replacement": name,
                    "revision": origin.get("revision", origin["tree"]),
                    "reason": "Combined implementation; review decisions before adopting.",
                }
            ),
        )
    e.validate(files)
    continuity.retain(
        continuity.decisions(left[1]),
        continuity.decisions(right[1]),
        continuity.decisions(files),
    )
    audit = {}
    policy.assess(files, name, work, audit)
    for source in here, peer:
        source.recheck(source.opt.name)
    if p is None:
        out = Path(tempfile.mkdtemp(prefix="proposal-", dir=work.parent)) / name
        out.mkdir(mode=0o700)
        e.materialize(out, files)
        return {
            "next": "INSPECT_CANDIDATE",
            "candidate": str(out),
            "snapshot": e.fingerprint(files),
            "scan": audit["scan"],
            "links": audit["links"],
            "installed": False,
        }
    # Only reviewed bytes populate the index. Never run incoming hooks or
    # automatic conflict resolutions. This private result still requires inspect.
    e.materialize(p, files)
    e.git(p, "add", "--", ".")
    tree = e.text(p, "write-tree")
    check(e.tree_files(p, tree) == files, "staged content or modes changed")
    message = "Consolidate reviewed implementations as " + name
    if core := child_env.getenv("PULL_SKILL_MODEL_CORE"):
        message = f"[AI] {message}\n\nCo-Authored-By: Hermes/{core}"
    args = [a for tip in parents for a in ("-p", tip)]
    tip = e.text(
        p,
        "commit-tree",
        tree,
        *args,
        "-m",
        message,
        person=True,
        identity_from=dest if name == opt.name else p,
    )
    check(
        e.text(p, "show", "-s", "--format=%P", tip).split() == parents,
        "unexpected candidate parents",
    )
    e.git(p, "update-ref", "refs/heads/main", tip)
    policy.history(p, tip)
    out = Path(tempfile.mkdtemp(prefix="proposal-", dir=work.parent)) / name
    e.init(out)
    e.fetch(out, str(p), tip, tip)
    e.integrate(out, tip)
    check(
        e.inventory(out, False) == files and s.probe(out)[0] == tip,
        "final package differs",
    )
    return {
        "next": "INSPECT_CANDIDATE",
        "candidate": str(out),
        "tip": tip,
        "parents": parents,
        "tree": tree,
        "scan": audit["scan"],
        "links": audit["links"],
        "installed": False,
    }


if __name__ == "__main__":
    os.umask(0o077)
    try:
        print(json.dumps(comparison.report(comparison.options(build=True)), indent=2))
    except (
        e.Stop,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OSError,
        RecursionError,
    ) as exc:
        print(
            json.dumps(
                {"error": str(exc) if isinstance(exc, e.Stop) else type(exc).__name__}
            )
        )
        sys.exit(2)
