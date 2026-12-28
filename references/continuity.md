# Origin, decisions and platform evidence

Use this guide when a transfer reveals ambiguous intent, changed behavior, platform coupling, or an intentional split. Ordinary use of the transferred skill does **not** require this guide, these tools or the original conversation. Keep SKILL.md about today's behavior, how to use it safely, when not to use it and necessary setup. Keep historical deliberation in the skill's own `references/transfer-notes.md`, an ordinary tracked, non-executable Markdown file at the top level of `references/`. The standard skill view lists this file; its contents are requested separately. Never hide a current safety rule, prerequisite or compatibility restriction only in the history.

## Before proposing a rewrite

First check what can be obtained, installed and configured for the **original** implementation. Provision approved prerequisites during the pull. Do not require an end-to-end website test, redesign, new skill name or cross-platform plan to perform ordinary setup. Use the following design questions only for a real incompatibility, a material ambiguity or a requested change of purpose.

1. From the actual prototype and its callers/tests, identify the observed contract, inputs, outputs, durable effects and failure behavior. Distinguish current working behavior from the author's claimed aim. Name the source skill and exact shared commit or plain payload fingerprint.
2. If a missing fact changes the design, stop and ask. Examples: Is this a preview or a submission? Which side owns the data? What does retry mean after a partial effect? Is interactive login part of acceptance? Do NOT implement a best guess. Capture a sanitized summary of the owner's answers with explicit permission to share it. Distinguish clarification of an ambiguity, a new requirement, a model inference and an unanswered question. Don't copy the conversation, identity, contact details, live endpoints, data paths or authorization. Where disclosure is not authorized, record only that a local decision is withheld and must be resolved again, or decline transfer.
3. Offer real alternatives: retain the original; adopt a shared improvement; reuse a tested common contract with explicit OS adapters; keep independent variants; start a new skill under another name; or decline. Explain what each gains and loses. A fast-forward does not settle this. Don't let the newer, more elaborate or better-tested side decide the purpose for the other owner. Get separate approval for a rewrite and its name. Preserve the old implementation. A fundamental rewrite normally gets its own repository, tests, version, setup, trigger and name. Keep it functional without its prototype, and include a normal dependency declaration if it actually calls another skill.
4. Record the decision **in the shared implementation commit**, not just in local state. Use a short ID unique within the history, preserved when transferred. Do not log every routine fix. Use `platform` for compatibility evidence only, `intent` for changed purpose, `rewrite` for reimplementation, and `split` for independent continuing lines. For a different name, add a [new-name notice](#new-name-notices). Never create a fake old SKILL.md, silently migrate callers, or remove the original.

## Exact Markdown format

UTF-8, LF, non-executable, at most 64 KiB and 64 entries. Start at the first `## ` with no preamble. Replace placeholders; the revision is the actual full lowercase 40- or 64-hex source commit or content fingerprint, not a branch, a short hash or this commit's future ID. Use lower-case skill-style identifiers. One nonempty line per required field, exactly as labeled. Expand with paragraphs or `###` headings. A new `## ` starts another entry. No commands are executed. This example is illustrative, not a claim of tests run:

```text
## preview-v1 | split | old-mail | FULL_SOURCE_REVISION
Original: The prototype assembled messages; it did not specify who should authorize sending.
Owner input: The receiving owner newly required a preview only. This was not established by the prototype.
Decision: New independent skill; do not change the old agent's delivery policy.
Differences: Reuse formatting. Remove the send step, session reuse and implicit mailbox choice. Old callers need review.
Return: Keep delivery here, adopt only formatting, or evaluate the new name beside the old one. Roll back caller routing if needed.
macOS: partial - rendering fixture only; no interactive mailbox test.
Linux: untested - no graphical runner; verify the account adapter and desktop path.
Windows: unsupported - the current integration uses an OS-specific credential helper.
```

OS lines have `tested`, `partial`, `untested` or `unsupported`, a literal ` - ` and an explanation. Cite the tested revision, runner OS/architecture, versions, exact safe tests, outcome and gaps. If the revision is a pre-change baseline, say so. A claim belongs to that scope, not all later commits. A `tested` label is not certification by this tool. Preserve every old entry verbatim. Append corrections as new IDs explaining what they supersede; conflicting evidence requires owner review. A major rewrite may still have the original name when continuity was explicitly chosen. Use the same name as `source` in that case.

## New-name notices

For a `rewrite` or `split` under a different name, put an inert, non-executable JSON file under 16 KiB in the **new skill** at `references/supersedes/<old-name>.json`, one per original. For a single original, `references/origin.json` is also accepted. For example, `mail-preview` would carry `references/supersedes/old-mail.json`:

```json
{
  "schema": 1,
  "prototype": "old-mail",
  "replacement": "mail-preview",
  "revision": "FULL_SOURCE_REVISION",
  "reason": "Preview omits the original delivery step."
}
```

Use the exact original name for `prototype` and the filename stem under `supersedes/`. Set `replacement` to the new skill’s declared name. Replace `FULL_SOURCE_REVISION` with the same full lowercase commit ID or content fingerprint as in the matching `references/transfer-notes.md` entry. Keep any `reason` brief and safe to share. Verify notices generated by `consolidate` rather than adding duplicates. To discover a successor by its old name, compare against the authorized library; a direct skill directory cannot search siblings.

## How to review on return

- `SUCCESSOR_AVAILABLE` supplies candidate names and a `review_reference` convention, not proof of content or permission to fetch them. Ask before inspecting a new package. Check each approved new name separately against the whole library. Verify the prototype notice, source revision, original behavior and actual code. Legacy notices may have no notes. Missing evidence stays unknown; ask instead of reconstructing history. If both original and replacement exist, examine the original by its exact direct path when needed, not by following the replacement. A successor never satisfies a dependency on its predecessor.
- Read the candidate's note via `inspect NAME ... --review`, then read `REVIEW_DIRECTORY/NAME/references/transfer-notes.md` as inert data. Never load untrusted skills with skill_view. For an already trusted installation use skill_view with `file_path` set to that relative path. Plans summarize IDs, claimed OS states and digests, not the owner's words. For a blocked row don't fetch a work copy by other means. Ask for an authorized source-side explanation. The parser checks shape, notice consistency and preservation at compared tips, not the truth or completeness of old claims. Earlier deletions invisible at both tips need independent history review.
- Compare the two owners' goals in plain language. Say: “Previously X. The other owner clarified Y and separately added Z. That results in A, loses B, and leaves C untested. Is that the goal on this agent?” Explicitly offer keeping both. Do not recommend adoption of a new objective without an answer. Confirm new decisions by name only after that discussion. A source owner's decision is not permission here.

## Platform and dependency review, including same-OS pulls

For the root and every relevant edge, separate (1) skill dependencies and caller constraints, (2) packages and native libraries, (3) components such as browser binaries, proxy programs, helper applications or desktop bridges outside Git, (4) local account bindings, permissions, certificates and runtime state, (5) infrastructure needed to verify the result. A package name is not an installed binary; an installed binary is not a working interactive workflow. Never copy user profiles, browser state, cookies, private keys, captures or grants. Don't auto-install or run a peer's setup code. Inventory declared versions and lockfiles; record the actual provenance of external projects, supported versions and provisioning responsibilities. Ask the owner where state and tools live if they aren't specified. Walk declared, conditional and inferred edges even through otherwise identical checkouts. Inspect scripts, imports, process launchers, prose and external references for missing edges. `dependency_review` is a lead, not a complete dependency solver.

### When the skill is an index into a separate application

1. Trace each requested behavior to its real entry point, authoritative specification and state owner. A status script can require both a ledger and the files it describes, even when it imports only the standard library. A monitoring tool may be optional for the primary task. Classify dependencies by operating mode, not by mention count.
2. If the owner authorizes a separate project inventory, deduplicate the referenced programs and check those literal relative paths against that project's own pinned revision, working files and scoped status. Use `git --literal-pathspecs -C "$project" ls-tree -r "$tip" -- "$relative"` per validated path from the project root. Compare with the receiver's actual prerequisites. Report cited, present and tracked counts separately. Do not infer whole-project cleanliness from selected paths or read live records just to establish a code dependency.
3. Transfer existing code first. For a requested **reporting** or **independent** mode use the original application's documented entry points and approved bindings. Test missing outputs and stale state with local fixtures. Do not propose a new consumer merely because setup is missing. For **takeover**, require an approved cutover, a quiesced original writer, a consistent recoverable snapshot, reconciliation against real outputs and one designated writer before resuming. Never start two writers on a shared ledger as a portability test.
4. Record the application revision and compatibility boundary alongside the skill revision when sharing is approved. Keep data, machine identities and active checkpoints out of the skill. An installable external application is ordinary setup, not a reason to reduce the requested scope. A future live operation remains a separate decision.

### Platform evidence

`transfer.matrix` is the declaration, `signals` are bounded static leads by file and line (one per class), `setup_fields` names relevant fields, and `decisions[].claims` are past statements. No tests run during inspection. Unknown is not portable or unsupported. The platform is where the code runs, not where the model runs. A Mac-built Python library may already be portable. Conversely, two Macs may differ in architecture, GUI access, browser builds, system permissions, trust and local apps. A declared OS exclusion is a stop. A prior unsupported claim requires fresh review even after a port. A simulation, container or API smoke test does not validate a different desktop.

For a browser workflow, verify the browser package **and** its exact engine build, automation driver, architecture, GUI/display availability in the executing session, human login handoff, profile isolation, proxy/service ownership, loopback bindings, certificate policy, and restart/recovery. On macOS check application paths, Keychain and Automation/Accessibility permissions as applicable. On Linux verify shared libraries, display/session, sandbox and secret store. On native Windows check launch, path quoting, file locks, ACLs, trust store and OS adapters. A Linux environment on Windows is a separate target, not a Windows test. Prefer offline fixtures with a fresh disposable profile and no live submissions. Never use an actual mailbox, browser session or external account just to test portability.

For each claimed OS run the shared behavior tests, adapter contract tests, and a safe end-to-end smoke test for interactive work on real representative runners. If a runner is missing, label its coverage **untested** and state why. Preserve the actual source evidence; for example, macOS-only development with an owner-reported successful run, no evidence elsewhere. Never advertise portability or silently broaden `platforms`. A missing runner for a different OS is not a reason to decline an installation on the intended one. Consider a separate port only when requested or when testing and documented platform constraints establish it is necessary.

## Document the limitation when first encountered

When a transfer needs platform notes, agree on the evidence, then append a reviewed entry in a private draft or follow up through the receiver’s native editing tools. Never add prose to an otherwise unchanged skill silently. Verify that the record identifies the source revision or fingerprint, describes the actual blockers and separates observed behavior from untested claims. Reinspect any revised candidate. Never change a peer or assume one platform’s success proves another’s.
