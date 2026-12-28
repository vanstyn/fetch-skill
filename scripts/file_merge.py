"""Three-way content reconciliation. Never ask a working repository for a base."""

import base64
import json
import os
import tempfile
from pathlib import Path

import engine as e


def _edits(original, side):
    """Return edits in base coordinates, or None for a possible shift or move."""
    if len(original) == len(side):
        # Matching blocks can agree in both directions and still move an
        # untouched line. A replacement must stay at its actual line number.
        edits = [
            (i, i + 1, (new,))
            for i, (old, new) in enumerate(zip(original, side))
            if old != new
        ]
    else:
        # Only combine a length change if it is a single contiguous edit.
        start = 0
        while start < min(len(original), len(side)) and original[start] == side[start]:
            start += 1
        stop, end = len(original), len(side)
        while min(stop, end) > start and original[stop - 1] == side[end - 1]:
            stop -= 1
            end -= 1
        edits = [(start, stop, tuple(side[start:end]))]

    # Repeated context is fine; a changed line that could match elsewhere
    # is not. This also rejects ambiguous insertions/deletions in a run.
    old_lines, new_lines = set(original), set(side)
    for start, stop, lines in edits:
        if not new_lines.isdisjoint(original[start:stop]) or not old_lines.isdisjoint(
            lines
        ):
            return None
    return edits


def _merge(base, here, there):
    # Do not guess about concurrent creation, deletion, mode changes or opaque data.
    if not all((base, here, there)) or not base[0] == here[0] == there[0]:
        return None
    if any(len(item[1]) > 128000 or b"\0" in item[1] for item in (base, here, there)):
        return None
    try:
        original, local, incoming = [
            item[1].decode().splitlines(keepends=True) for item in (base, here, there)
        ]
    except UnicodeError:
        return None
    if max(map(len, (original, local, incoming))) > 2500:
        return None
    edits = set()
    for side in (local, incoming):
        changes = _edits(original, side)
        if changes is None:
            return None
        edits.update(changes)
    result = []
    pos = 0
    prev_insert = False
    for start, stop, lines in sorted(edits):
        # Insertions at a shared boundary may disagree on order. Two edits to
        # adjacent *lines* do not overlap, but still need behavioral review.
        if start < pos or (
            start == pos and (prev_insert or (start == stop and pos > 0))
        ):
            return None
        result.extend(original[pos:start])
        result.extend(lines)
        pos = stop
        prev_insert = start == stop
    result.extend(original[pos:])
    return base[0], "".join(result).encode()


def reconcile(base, here, there):
    """Return proposed files and unresolved paths. No base: only additive changes."""
    result = dict(here)
    conflicts = []
    for path in sorted(set(here) | set(there)):
        old = (base or {}).get(path)
        local = here.get(path)
        incoming = there.get(path)
        if local == incoming or incoming == old:
            continue
        if local == old:
            if incoming is None:
                result.pop(path, None)
            else:
                result[path] = incoming
        elif (combined := _merge(old, local, incoming)) is not None:
            result[path] = combined
        else:
            conflicts.append(path)
    return e.validate(result), conflicts


def identity(directory):
    if directory is None or not directory.exists():
        return None
    info = directory.stat(follow_symlinks=False)
    return [info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None)]


def load(state, key, directory=None):
    """Only snapshots saved after verified Hermes operations can prove a deletion."""
    path = state / (key + ".json")
    if not os.path.lexists(path):
        return None
    e.check(
        path.is_file()
        and not path.is_symlink()
        and path.stat().st_uid == os.getuid()
        and not path.stat().st_mode & 0o077
        and path.stat().st_size <= 2 * e.MAX_SIZE,
        "invalid private receipt",
    )
    try:
        obj = json.loads(path.read_bytes())
        e.check(obj["key"] == key and obj["schema"] == 1, "wrong receipt")
        files = e.validate(
            {
                n: (mode, base64.b64decode(text, validate=True))
                for n, (mode, text) in obj["files"].items()
            }
        )
        e.check(
            all(type(v[0]) is bool for v in files.values())
            and obj["digest"] == e.fingerprint(files),
            "invalid base snapshot",
        )
        if obj.get("directory") != identity(directory):
            return None  # Same name, different installation.
        return files
    except (AttributeError, KeyError, ValueError, TypeError, RecursionError) as exc:
        raise e.Stop("invalid base snapshot; review privately") from exc


def save(state, key, files, directory=None):
    payload = {
        "key": key,
        "schema": 1,
        "directory": identity(directory),
        "digest": e.fingerprint(files),
        "files": {
            path: [mode, base64.b64encode(raw).decode("ascii")]
            for path, (mode, raw) in files.items()
        },
    }
    with tempfile.NamedTemporaryFile(dir=state, mode="w", delete=False) as tmp:
        try:
            json.dump(payload, tmp, separators=(",", ":"))
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, state / (key + ".json"))
        finally:
            Path(tmp.name).unlink(missing_ok=True)
