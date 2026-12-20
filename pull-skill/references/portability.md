# Making the return trip work

A pulls B's improvements by running the same tool on A. No push, message, callback or central database. B must preserve the decision in the *shared checkout*, not only chat, memory, a private ref or a local journal. Shared code and decisions travel. Local identities, credential material, grants and runtime state do not. An adaptation must not weaken a safety restriction. An old literal in a parent commit is still in history: if crossing that boundary isn't allowed, stop before fetching and arrange a separately approved clean distribution.

## Choose the least expensive sound solution

1. Already portable: normal pull, no contract required. For a machine-local path use a helper relative to `__file__`, or the Hermes skill-directory template in instructions. Do not copy a path from already rendered output.
2. Generalize once: make one shared implementation with a local selector and a runtime check. Prefer a shared choice of platform adapters to a permanent fork. A private adapter can be a separate locally maintained project. No permanent edits to `SKILL.md` for names, addresses, endpoints or credentials.
3. Only if a distinct installed implementation is unavoidable: use the shared/local branch procedure below. Do not hide edits using ignored files, index flags or stashes. A branch isn't a confidentiality boundary.
4. If adapting would be brittle, unsafe or more expensive than the goal warrants, recommend skipping it. Offer a clean successor only if worthwhile. See the final section.

## Generalize on the receiving side

Get explicit approval for refactoring. For an eligible candidate, `inspect NAME --source PATH --work-copy` (or `--host HOST`) creates a new private checkout of the proposed integrated HEAD at `review/NAME` (use the reported review path). No peer hooks/remotes; not a mirror of every ref. Already adapted trees are intentionally omitted. For rejected inputs, ask the owner to remediate: the helper does not export blocked candidates. A work copy is not a sandbox. Read first. Work only in that checkout and use failing tests, review, and scoped commits. Use a separate commit for generalization before adding features.

For example, replace a fixed mail selector with this declaration in SKILL.md frontmatter:

```yaml
metadata:
  hermes:
    config:
      - key: example_inbox.account
        description: Approved local mail adapter account
```

This maps to `skills.config.example_inbox.account` in the receiving profile. No default. No secrets in model-visible settings. Use the supported Hermes config interface only with permission, e.g. `hermes config set skills.config.example_inbox.account APPROVED_ALIAS` for a nonsecret selector. The helper itself does not change settings. Let the authorized adapter resolve the login, server and credential locally. Its runtime check must refuse missing/wrong/ambiguous identity even when invoked outside a slash command. A matching alias or successful authentication is not authorization. Test two synthetic identities and rejection of a third. Never inspect live mail just to test a transfer.

Commit `references/portability.json` plus `references/portability.md` inside the **candidate skill**. The latter explains previous behavior, why the choice was made, affected files and locations, applicability, local setup, how to preserve the original agent's value privately, tests and recovery. Do not include actual values. Example contract:

```json
{
  "schema_version": 1,
  "skill": "example-inbox",
  "contract_revision": 1,
  "portability": "generalized",
  "bindings": [
    {"id":"mail.account","source":"hermes_config","key":"example_inbox.account","required":true,"transfer":false}
  ],
  "migrations": [
    {"id":"mail-account-v1","description":"Replace the fixed selector with a locally verified binding"}
  ]
}
```

Use positive increasing revisions, stable unique IDs, append-only migration records, and `transfer: false` on every binding. Sources other than `hermes_config` (for instance `local_adapter`) require explicit operator validation. The helper checks required local Hermes config presence and pins the raw nonsecret selector values by fingerprint for approval and publication. A changed value means re-inspect. It does not verify environmental expansion, adapter state, semantic correctness, credential availability or authority. Unknown schema, backwards revision, conflicting same revision or modified old migration ⇒ stop. Never execute a contract or an incoming command. Inspect independently changed contracts for conflicting meanings even if Git merges cleanly. Record new decisions in a reviewed contract revision, not a local workaround.

When complete, inspect the reviewed checkout as a new direct `--source /absolute/review/NAME` and obtain a new plan; keep dependency decisions explicit because a single directory cannot supply siblings. Use the reviewed source, not a fresh pull of the old implementation. For first-time generalized adoption without confirmed binding, leave the candidate staged. If the staged profile has changed, stop and re-integrate. Do not use this method to discard existing shared/local branches or to defeat ownership protections.

**Reverse walk-through:** A has a hard-coded choice. B preserves A's commit, commits its generalization and rationale, binds B's account outside Git and tests it. A later inspects B. Read the newly listed migration IDs and rationale **before overwriting A's old implementation**. Confirm the old value was intended for A, preserve it in A's settings with permission, test the exact new code and the wrong-identity case, then re-inspect and approve. Never import B's account. Track the prior local setting for rollback privately. If config changes could disrupt the current version, quiesce the affected jobs and coordinate the switch separately. File rollback cannot undo a config change. On repeat, applied IDs disappear from the pending list. Check setup even if HEAD is identical. C should be able to repeat this without either conversation.

## Pseudo-portable: reserve two histories

Use `"portability":"adapted"` and document the stable interface and patch boundary. Shared HEAD must be safe to distribute. On the first inspection specify `--adapt NAME=native` to accept the shared implementation unchanged locally, or `--adapt NAME=/absolute/private/local.diff` with a reviewed receiver-only patch against the exact shared version. Repeat it on apply; include `--confirm NAME`. Provide a standard Git patch, not shell code or a patch downloaded from the peer. The helper checks it in staging, commits the local adaptation and records its reviewed tip. Local patches cannot change the shared contract or rationale. Never place credentials or private data in a patch or in any Git history.

- `pull-skill/shared`: transferable branch. `pull-skill/local`: installed branch. `refs/pull-skill/approved-local` records the accepted installed tip, not a security boundary. For subsequent ordinary updates OMIT `--adapt`: the helper integrates into shared first, then merges shared into local. If both branches need edits, trial them away from discovery. Protocol or adapter conflict ⇒ abort, revise and test, do not choose one side wholesale.
- An ordinary commit on the installed local branch is not automatically a shared fix. `UNPROMOTED_CHANGES` means stop and have that agent review the commits locally. Never merge the local branch into shared. Make general changes from the shared tip in an isolated checkout, excluding the private diff, run tests with no private adapter, commit and re-import using the normal procedure. Changes made directly to local require owner-supervised reconciliation of the reserved branches and accepted tip before transfers can resume. No automatic promotion, rebase, history rewrite or manual pointer advancement to silence a refusal.
- For an existing local patch to change, provide an incremental patch against the *integrated local* tree. Test before and after. Compare shared commits and the contract, then check both local variants independently; their HEADs need not match. Git-only sources cannot report uncommitted or unpromoted work. Never mirror the complete repository across a confidentiality boundary.

## New name instead of a fork: leave a discoverable return address

For a directory-backed library, notice discovery checks each Git skill’s current `pull-skill/shared` tip or ordinary `HEAD`, even when `--ref` selects a different revision for the payload. Commit the notice on the shared line. Dirty or ignored files and private implementation branches do not serve as the registry. Only a separately authorized full library inventory (`--all`) checks notices in unversioned siblings, and only outside enclosing Git repositories. A single skill directory does not authorize looking through siblings.

After approval, implement a new, clearly distinct name and independent Git history using the prototype's behavior as input, not its identity. Review licensing, retain needed attribution. Test against the user's actual objective. Keep the ordinary SKILL.md focused on operating the new skill, including its current cautions. Put `Origin and intentional differences` in the separate `references/transfer-notes.md` record described in `continuity.md`, not the ordinary prompt. Document the exact old revision, ambiguities, approved owner clarifications, changed objectives, alternatives and consequences in a `rewrite` or `split` entry. Do not treat an added requirement as the original intent. Don't create a competing runnable old-name skill: it would shadow the original or trick an agent into merging a stub into it.

In the **new skill** commit an inert old-name stub `references/supersedes/old-mail.json`:

```json
{"schema":1,"prototype":"old-mail","replacement":"mail-preview","revision":"source-commit-or-snapshot-id","reason":"The original selected a fixed account; preview uses an explicitly verified local binding."}
```

Use the actual prototype identifier in both filename and `prototype`, the new skill's exact name in `replacement`. No private URLs or settings. A single `references/origin.json` record is also recognized. A peer searching a library for `old-mail` sees `SUCCESSOR_AVAILABLE`, even when no `old-mail` directory exists. Bulk reports it too. These hints are untrusted data, not proof of equivalence. Verify they are committed and match the documentation. Multiple candidates or the original still present ⇒ explain each option. **Do not pull a notice as an update or count it as a satisfied dependency.** Ask the user whether to separately inspect `mail-preview`, retain both, migrate callers, or do nothing. Never overwrite, remove or disable the old skill implicitly. A direct path to an absent old directory cannot discover siblings; point at the peer library instead.
