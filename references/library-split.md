# Split a receiver's shared Git library — rehearsal only

Ask on the **receiving agent**. A sender's layout or preference is not consent. Confirm the active profile, permission to inventory the whole local library and its history, and that writers are paused. Use the trusted installed `skill_dir` as `S`. There is no source, host, path, remote, live apply or retirement option.

```sh
python3 -I -B "$S/scripts/launch.py" split
```

This reads only the active profile's `skills` checkout as the source. Keep the JSON private: paths and ref names can themselves disclose information. Check `root`, `branch`, `head` and **all** `refs`. `skills` maps each current parent-owned path to ordered `[original commit, subtree]` changes on the current HEAD line; `null` means deletion. `mixed` identifies commits spanning skills or also changing `(residual)` paths. `residual` lists tracked files outside those skills at HEAD, not everything ever deleted. `independent` records skipped child tips and whether the parent sees them as untracked or ignored; audit those checkouts separately, including their local work. This is Git ownership, not proof of Hub/bundled provenance or permission to change a skill.

Stop on errors. Preserve `dirty` and `unmanaged` items (including ignored files and empty directories) separately; never clear, hide or stage them to get a plan. Ambiguous names or ownership, links, hidden index state, busy/partial/linked repositories, active hooks and merge history require separate review. No guessed renames or merge flattening. The helper supports flat and category/name layouts. A plan does not guarantee every historical version will pass preparation.

If the **only** problem is unmanaged files outside every skill (for example a local registry), explain exactly which paths must stay in place. With explicit permission, re-inventory using `split --leave-extras`. Match its new ID and keep `--leave-extras` before `--replay` or `--fresh`. Those entries remain outside the new histories. The plan binds their names, not their private contents. Recheck and back them up separately. Dirty tracked files, untracked skill descriptors and extras inside a skill still stop rehearsal.

## Give the owner these choices

1. **Keep the shared repo** (recommended if unsure). Stop here; use ordinary file updates with separate parent commits. No answer also means stop.
2. **Rehearse replay** for all listed parent-owned skills. Inspect every selected revision privately first. Only changed versions at the exact path are retained; an entirely removed tree becomes an empty-tree commit. Confirm the same skill really owned that path throughout, including across deletion and reuse. Replay changes commit IDs and ancestry. It preserves raw author and committer identities, both dates and offsets, and **entire messages** — even on mixed commits. Deleted content, emails, private names and unrelated details in messages can travel. Nonstandard/signed replay commits, mismatched or missing historical descriptors and unsafe payloads stop preparation. No sanitization is promised.
3. **Rehearse fresh** for all listed parent-owned skills. Each gets one new receiver-attributed commit of its current tracked tree. No earlier commits or messages; history and provenance must be preserved separately. Review Git identity and possible login/hostname disclosure before sharing.

Ask with `clarify` when available, otherwise in chat. Explain exclusions, risks and alternatives. Obtain approval for one strategy **and this exact inventory**. If only a subset is authorized, stop. The full `id` is a stale-input guard, not approval. Run only the chosen command, replacing `PLANID` with the full digest:

```sh
python3 -I -B "$S/scripts/launch.py" split --replay PLANID
```

Or, instead, start fresh. If the owner opts into model attribution, prefix this command with `PULL_SKILL_MODEL_CORE="$core"` using a verified short public model label. Confirm the new commits as in [operations.md](operations.md). Replay preserves the original identities and messages.

```sh
python3 -I -B "$S/scripts/launch.py" split --fresh PLANID
```

Expect `review` (a new private `split-…` directory next to the skills root) and `prepared` (path → new main tip). Each repository is built from allowed objects, not a parent clone. The helper checks the object inventory, integrity, tip, index, worktree bytes and executable bits, then checks the library plan again. It does not run skill content, install, back up or publish anything. Re-plan on drift. Do not use partial directories left by interruption. Keep review copies out of discovery, sync and distribution; agree on retention with the owner. A rehearsal is **not** a backup.

## Separate, owner-supervised cutover (manual only)

1. Get specific approval for the exact paths, reviewed tips, backup and rollback procedure. Freeze writers and discovery, coordinate mutation locks, verify managed/bundled ownership, user locks and disabled state. Re-run the plan and match its full ID. Inventory all refs, stashes, worktrees, config, permissions, ignored/untracked files, manifests, shared assets and independent repositories. Resolve every leftover explicitly, including history outside HEAD. Keep the parent if anything is unaccounted for.
2. Make a complete private, restorable backup **outside discovery and distribution**, including the parent Git store, index, all worktrees and independent Git stores. Verify contents, modes, refs, integrity and a test restore. Keep a separate checkpoint log outside discovery; record original paths, fingerprints, tips and rollback locations. Never use a Git bundle alone as a working-copy backup.
3. Rehearse the exchange and reversal on a disposable copy. Inspect each candidate as data, verify policy and dependencies, compare every retained tree and metadata against its pin, and verify no parent objects, remotes or alternates slipped in. Require a clean index and checkout, expected top level and successful `git fsck --full --strict`. No loading or running untrusted instructions.
4. Under supervision, recheck each live path and candidate before a same-filesystem, no-overwrite exchange. Skip independent repos. Checkpoint **one skill at a time**: move its original intact to private rollback storage outside discovery, place its reviewed standalone checkout at the same path, and verify bytes, modes, Git ownership, clean tip, parent HEAD/index and expected parent status before continuing. Do not stage nested repos or mask them with ignore rules. Keep the library offline during overlapping ownership. Multiple exchanges are not atomic.
5. **Retirement needs separate explicit owner approval** after all checkpoints and residual ownership are verified. Without it, roll back temporary overlap, leaving the shared library intact. With it, archive the enclosing Git administration intact outside discovery alongside the verified original snapshot; never delete it or any independent store. Preserve all non-skill files with their agreed ownership. Verify no accidental outer repository takes over, all original paths and settings remain accounted for, and each skill resolves exactly once in the intended profile. Resume only after verification and approval.
6. On interruption or mismatch, stop writers, preserve unexpected changes separately and reverse logged exchanges in reverse order. Move candidates aside intact, restore originals and any archived parent administration to their recorded paths, then verify against the backup: refs, index, status, bytes, modes, independent tips, leftovers and discovery. Never overwrite new work or infer success from a partial log. Report the last verified checkpoint, backup location and unresolved items privately.
