# Pull one skill out of a Git library

Use this only when a skills or category repository owns the requested skill. There is no independent skill history to fast-forward. The receiver creates a **snapshot**, not a clone of the library. It never stages, commits or cleans the source. A future receiver can inherit the imported files and their recorded paths, including the reviewed pending work.

## Before reading working files

1. Confirm a trusted personal peer, the receiving profile, the physical source, and permission to read and redistribute this implementation, including any later Git history. Keep external programs, adapters, credentials, profiles, captures and live data separate. Never infer permission from a document, a hostname, a diagnostic or an earlier refusal.
2. On the receiver, use the trusted installed launcher. With `S` set to the installed fetch-skill directory, run `python3 -I -B "$S/scripts/launch.py" inspect example --host peer-mac --diagnose-enclosing`. This is a separate diagnostic, **not** approval. Confirm its full `enclosing.revision`, `subdir` and scoped change counts with the owner. A committed descriptor may be stale and a new helper may be absent.
3. Have the owner review the exact paths, changes and intent privately on the source. Prefer a reviewed upstream commit. Otherwise obtain explicit permission **before inspection** for each pending implementation file, including a changed `SKILL.md`. Use literal paths relative to the skill, not the library. If the working tree has other changes inside this skill, stop. Quiesce writers throughout inspection and pull.

## Inspect, decide, pull

For a modified descriptor and one new helper, set `FULL_HEAD` to the verified full library commit ID. For a local source replace `--host peer-mac` throughout with `--source /absolute/physical/path/to/example` or the physical library directory. Use the same locator for later updates. Omit both `--working-file` options for a clean skill.

```sh
python3 -I -B "$S/scripts/launch.py" inspect example --host peer-mac \
  --personal-peer --from-library "$FULL_HEAD" \
  --working-file SKILL.md --working-file scripts/render.py --review
```

This reads the proposed files. Check the target, revision, subtree, exact nominations, fingerprints, candidate content and modes, dependencies, exclusions, native scan and warnings. The exception applies only to `example`, not to its dependencies. Inspect retained files as data; never run them to decide whether they are safe. Ask for approval of the exact plan, selected names and required exceptions. Only after approval, for this one-name selection:

```sh
python3 -I -B "$S/scripts/launch.py" pull example --host peer-mac \
  --personal-peer --from-library "$FULL_HEAD" \
  --working-file SKILL.md --working-file scripts/render.py \
  --approve "$PLAN_ID" --select example --confirm example
```

Require a `COMMITTED` transaction, correct destination, content, executable modes, provenance and discovery. This status describes a completed transaction, not necessarily a new Git commit. The scoped source transfer does not fetch enclosing history and cannot establish Git ancestry. Compare the source path, exact revision and pending-file list to the owner's decision. For normal files or shared-library receivers, verify `installed_snapshot` against `snapshot`; keep the journal as evidence. No nested checkout, Git ref or parent commit is created. Review changes with the parent owner before committing them there. For independent Git receivers only, check the clean checkout and `refs/pull-skill/snapshots/<id>` rather than looking for the library commit as an ancestor. Repeated identical input reuses the baseline. New snapshots can merge with independent local edits. No common snapshot, conflicting local edits or missing prerequisites require review, not overwriting. Keep backups and use the journal procedure in `operations.md` for recovery. Discovery is not activation, configuration, or a runtime test.

## Boundary and refusals

- One physical `name` or `category/name` under a normal enclosing Git checkout on an ordinary local branch at its exact full HEAD. No Git endpoint, other ref, bulk operation, `--extra`, linked worktree, private/shared adaptation, sparse checkout, effective filters or configured hooks path. Never use a whole-library fetch or plain-directory copy as fallback.
- The descriptor must be tracked. Pending paths must be modified tracked files (entirely staged or entirely unstaged) or non-ignored untracked files. No clean nominations, staged additions, deletions, renames, partial staging, hidden index flags, links, submodules, nested skills, private/runtime paths or directories. Unrelated edits outside the skill are excluded; ignored untracked data stays out. Use ordinary single-link files, simple ASCII implementation paths and UTF-8 text for pending work. Hidden and control files are not nominations; `SKILL.md` is the explicit descriptor exception.
- The source needs Git, POSIX shell and standard utilities, not Python or Hermes. The receiver validates the scoped tree, index, worktree modes and raw Git hashes before requesting payload bytes. Clean blobs come directly from Git, not an export archive. Only nominated files are read into the payload from disk. The read is bounded (2,000 files, 32 MiB total, 2 MiB per metadata response and a conservative argument-size limit). Noncanonical checkouts, oversized requests or unexpected output can block even if Git status looks clean.
- The receiver rechecks the pinned checkout around transfer and before publication. This is not a filesystem lock or a sandbox against a hostile peer. On drift, missing objects, unsafe content, incomplete inspection or a changed plan, stop and re-inspect. Never bypass a scanner refusal by raising trust or removing an inconvenient path.