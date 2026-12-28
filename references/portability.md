# Making the return trip work

A pulls B's improvements by running the same tool on A. No push, message, callback or central database. B must preserve the decision in the *shared checkout*, not only chat, memory, a private ref or a local journal. Shared code and decisions travel. Local identities, credential material, grants and runtime state do not. An adaptation must not weaken a safety restriction. An old literal in a parent commit is still in history: if crossing that boundary isn't allowed, stop before fetching and arrange a separately approved clean distribution.

## Choose the least expensive sound solution

1. Already portable: normal pull, no contract required. For a machine-local path use a helper relative to `__file__`, or the Hermes skill-directory template in instructions. Do not copy a path from already rendered output.
2. Generalize once: make one shared implementation with a local selector and a runtime check. Prefer a shared choice of platform adapters to a permanent fork. A private adapter can be a separate locally maintained project. No permanent edits to `SKILL.md` for names, addresses, endpoints or credentials.
3. If the source uses a private adapter, isolate and generalize the shared behavior first. Native transfers do not select a public branch from an installed folder. Keep any local-only adapter external and never expose private configuration. `adapted` and `pseudo-portable` transfers are blocked.
4. If sharing would be brittle or risky, keep both skills or stop.

## Generalize on the receiving side

With explicit approval use `inspect NAME --source PATH --work-copy` and edit only the proposed files under the reported review directory. This is not a checkout or sandbox. Review and test the selected behavior without network or account access. Do not bypass a blocked input by copying it manually.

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

Inspect the finished skill as a fresh direct `--source /absolute/review/NAME`. Obtain a new plan, confirm the result and verify on the receiver. On return, the other agent binds its own verified selector. Test a missing or mismatched binding before authorizing live use. For a new name, record provenance in `references/transfer-notes.md` and include the matching [new-name notice](continuity.md#new-name-notices) in the replacement skill.
