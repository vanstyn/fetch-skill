# Receiver operations

## Runtime and scope

Use `skill_view` to get the trusted **installed helper’s** `skill_dir` and put the literal absolute directory in `S`. Work in a trusted directory, not inside the incoming skill. Use the same receiver and profile throughout. Confirm `hermes --version`, then `python3 -I -B "$S/scripts/launch.py" inspect --help`. The launcher discovers the installed CLI and interpreter or matching Desktop bundle and runs the helper with the Hermes runtime. Do not execute a remote launcher or install arbitrary packages to make imports work. A missing native function or incompatible receipt is a stop, never permission for direct writes.

For [named sources](pull.md#source-forms), verify the profile ID separately from the SSH host and account. To list IDs on explicit request, use `python3 -I -B "$S/scripts/launch.py" agents` locally or add `--host desktop` for SSH. `default` selects the base profile. Use exact lowercase Hermes IDs, never display names. If the profile resolver, identity or skills directory is missing or unsafe, stop rather than choosing another profile. A named-agent source reads only its own skills directory, not configured external roots. Never activate the source.

The local runtime needs Python 3.11+, Unix filesystem semantics and the Hermes native skills tools. The direct SSH reader uses a system `python3` with isolated imports; use a 3.11+ interpreter on the peer. No remote Hermes service, Git tracking or peer plugin is required. Verify the SSH alias, account and host key with the owner. Never forward an agent or weaken verification. A local or mounted path needs neither Git nor SSH. Only explicit repository URLs, Git history diagnostics and the separate split rehearsal require Git. No repository credentials in a URL.

Use the normal profile’s skill catalog, not a guessed folder. Existing categories stay in place. New installations follow the configured creation directory and source category when supplied. Custom or external destinations may be shared with other agents: identify the actual path and require review. Stop on ambiguous, disabled, linked, protected, bundled, catalog, Hub or plugin targets. These are conservative helper rules, not claims about every operation Hermes allows. Use the owner’s updater for managed packages. A lock is not an invitation to unlock.

## The native boundary

`hermes_api.py` resolves native catalog candidates and checks ownership. It reads the literal installed descriptor using `skill_view(..., file_path="SKILL.md", preprocess=False)` and checks existing text targets before editing. This avoids executing a skill, installing its dependencies or expanding template variables. The linked-files summary is not an exhaustive inventory. Bounded, read-only enumeration supplies raw bytes, mode bits, files the viewer omits and data at non-Hermes sources. Never run received code to find out what it contains.

**Inventory limits are hard stops:** at most 2,000 files and 32 MiB of total file content per skill inventory, including the combined paths checked during an update. Exceeding either limit blocks the skill before optional changes can be omitted. Never truncate the inventory to fit.

`skill_delta.py` compares bytes and executable mode before classifying edits. It uses the receiver’s `ALLOWED_SUBDIRS` when available, otherwise the conventional four directories. A missing directory list is not permission to write arbitrary files. Root `SKILL.md` is special. `create` goes first for a new skill, a content `patch` updates the descriptor, and `write_file` or `remove_file` handles supporting text. No action or warning for an identical file.

**Native write limits are separate.** In the tested runtime they are 1 MiB per supporting file and 100,000 characters per text write. Within the inventory limits, an optional supporting file change over a native limit is omitted with a warning; any existing copy stays untouched. Review omissions and their licensing implications. A required omission, security refusal, unsafe path or unrepresentable descriptor blocks publication. An unchanged file does not get its own edit, but a safety check on the whole candidate can still block a requested change.

Only `tools.calls.handle_function_call("skill_manage", ...)` applies installed edits. Submit one native batch, with the receiver’s normal plugin discovery and approval mechanism. **After reconciliation**, count the actual operations across all selected skills, including descriptor edits and removals, not the number of differing files. The tested runtime allows 20 operations per batch; check the receiver’s actual limit. Stop rather than truncate or split a larger update. This includes a fresh copy of the full fetch-skill package: bootstrap it using the reviewed Skills Hub distribution, not a self-pull. Private analysis files, optional Git staging for explicit URLs and transfer records are outside the installed skill. No direct-write fallback, patching of Hermes internals, trust override, plugin requirement or automatic Git tracking.

## Results and recovery

Check both the process exit and JSON, including every selected row. Plans and dry runs have no applied status. Review `source`, `before`, `changes`, `conflicts`, `warnings`, `snapshot`, `content_equal`, `operations`, `consumers` and `links`. Snapshot IDs are content fingerprints (paths, bytes and executable flags), not Git IDs. `source_revision` identifies the selected repository commit when applicable. A zero exit alone proves nothing.

| Status | Meaning and next step |
|---|---|
| `COMMITTED` | The native tool returned the expected operations. The helper resolved the installed skill again and verified `installed_snapshot` against `snapshot`. This does not assert a Git commit or tested behavior. |
| `UNCHANGED` | No edits submitted. `IDENTICAL` means matching inventories; `RETAINED` can mean local differences remain. |
| `PARTIAL` | Optional differences were left alone. Read `warnings` and check for `installed_snapshot` before saying any changes landed. Never claim complete directory equality. |
| `PENDING` | A matching native approval record was found. Report `pending_id`; do not send the batch again. Review it in Hermes and verify the actual files after approval. No new merge record is saved for pending work. |
| `DECISION_REQUIRED` | Explain the concrete choice. No selection, approval or installation is implied. |
| `BLOCKED` | Review the reason, correct the underlying problem and inspect again. No forced fallback. |
| `UNVERIFIED` | Writes may have landed. Stop. Inspect installed bytes, Hermes ledger, approvals and relevant plugin receipts before deciding on recovery. Never retry blindly or replace the folder. |

Approved operations are checked under native mutation locks. An external editor, a plugin or a deferred approval can still change state. Preserve any concurrent work. Use a newly reviewed native edit if recovery is necessary. A plugin may keep its own Git record; verify its actual receipt and repository separately before claiming success. Without a plugin, local Git changes can remain pending.

Private files live under the active Hermes home: `pull-skill/native-v1/` holds owner-only source baselines and requested review copies; `cache/scratch/` holds temporary comparisons and drafts. Baselines contain file content, not just hashes. Do not share them. Remove only your own unneeded private drafts; losing a baseline means a later conflict may need a decision. Never assume older Git journals or a pending approval establish a new baseline.

Verify that the intended profile can see the skill. Refresh the owning session or start a new chat if needed. Review and test behavior separately, with no live side effects unless authorized. For the full disposable fixture suite run `python3 -I -B "$S/scripts/launch.py" --test` with Git and a compatible Hermes runtime. It does not test a live SSH peer.
