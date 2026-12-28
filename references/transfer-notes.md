## review-v1 | platform | pull-skill | be26a327cc21fc4811d3ecf7c7950371fcbcf512
Original: The referenced 0.0.2 commit preserved Git history but licensing, setup and portability still required manual review.
Owner input: Retain material changes of intent and cross-platform limitations for the next receiver without expanding every ordinary skill invocation.
Decision: Add reviewed transfer records and distinguish declared support, reported coverage and direct verification. No peer-side activation.
Differences: This build also supports an expressly requested documentation-only receiving commit. A Git fast-forward can still require a human choice.
Return: Review the comparison companion's minimum version, maintain the POSIX implementation or separately port and test native locking, staging and subprocess behavior.
macOS: partial - baseline offline suites and disposable authenticated same-host SSH; no claim about another machine's setup.
Linux: untested - validate the installed Hermes launcher, Git, tar, lock handling and same-filesystem recovery before deployment.
Windows: unsupported - native runtime depends on POSIX shell, fcntl and Unix filesystem semantics; a Linux subsystem is a different environment.

## comparison-v1 | platform | compare-skill | 9b52f40065b42c0419ba259807a8ad79a2b4cca0
Original: The referenced 0.0.3 commit compared exchange history and generated receiver instructions but did not have an explicit peer OS input.
Owner input: Assess the entire relevant dependency tree and prevent a newer rewrite from silently becoming the preferred implementation.
Decision: Keep OS declarations, observations, historical claims and receiver approvals separate. Require the companion transfer library 0.0.4 locally.
Differences: A new objective or unsupported target can now withhold a handoff even with clean ancestry. No remote edit, installation or runtime tests are performed.
Return: Reassess goals and dependency compatibility on the receiving system. Preserve both variants where appropriate.
macOS: partial - baseline local fixtures and same-host OpenSSH, not a real two-machine deployment.
Linux: untested - run both suites and verify the helper's POSIX and Hermes runtime prerequisites on an actual Linux runner.
Windows: unsupported - can be modeled as the comparison target, not used for the native POSIX bootstrap.

## unified-runtime | platform | compare-skill | 86209fc25805437b2c8f525e98d6747b3c352875
Original: Comparison 0.0.7 imported its sibling transfer library 0.0.6. Each package had an independent update path and a separate launcher.
Owner input: Keep natural-language operation primary. Combine both directories and histories for portability and use full Git-style locators in explicit shorthand.
Decision: One fetch-skill package supersedes the companion requirement in both earlier entries. Preserve the on-disk Git and recovery protocol. See references/history.md for both source tips and the rebase map.
Differences: A single launcher dispatches compare, inspect and pull. The comparison runs read-only and never approves an installation.
Return: Review the new package independently of old installations. Retain private edits, check callers, then choose whether to retire the older tools.
macOS: partial - original pair verified on local fixtures; no claim of cross-machine deployment.
Linux: untested - check the local Hermes runtime, POSIX tools, Git and recovery behavior independently.
Windows: unsupported - requires POSIX locking, shell and filesystem semantics.

## receiver-storage | platform | fetch-skill | 0e54271bfb3ce0ece66cf2aa678cc3df2f712ad7
Original: New installations always created a separate Git repository even when the receiver kept a single library or no Git working tree.
Owner input: Do not impose the author's per-skill Git convention. Keep history when a receiver chooses it. Eliminate unnecessary access, not the security scanner.
Decision: Preserve existing standalone Git history. Install new files without a nested repository by default. Keep individual Git as an explicit option and personal review records outside the skill.
Differences: Plain and shared-library receivers use fingerprints and provenance rather than an installed HEAD. Parent index and commits remain the owner's responsibility.
Return: Choose one receiver for a merge. Never promise Git ancestry from a file snapshot. Do not share private approvals. Recheck setup and local policy before changing layouts.
macOS: partial - confirmed the preceding two-agent documentation fast-forward; use disposable homes to test layout changes.
Linux: untested - validate the current launcher, local policy, SSH and filesystem behavior on Linux before claiming support.
Windows: unsupported - still uses POSIX locking and shell tools.

## receiver-compatibility | platform | fetch-skill | a5a34ae95ca520057894be2e00aa0dbe3226acc1
Original: The 0.0.9 baseline compared one name on both sides and lacked the receiver checks for consolidated results.
Owner input: Independent designs can serve the same purpose. Ask which behavior and name to keep without imposing the sender's storage layout or requiring global Git settings.
Decision: Verify fetch-skill 0.0.10 or later on each receiver before adopting a consolidated result. A match or another owner's decision does not authorize replacement, even on a fast-forward.
Differences: Files and shared subtrees supply snapshots, not Git ancestry. Joining two standalone histories exposes both and requires explicit review. New commits use receiver identity; Git may infer a login and host where permitted, but missing required identity under user.useConfigOnly stops the commit.
Return: Compare the chosen result rather than combining again. Check local callers and parent ownership. Keep the library or rehearse a split separately: replay retains identities and messages under new commit IDs; a fresh baseline omits prior history. Neither a pull nor a rehearsal migrates the library.
macOS: partial - On 27.2.1 arm64 (Python 3.14.9, Git 2.54.0), the 0.0.10 development build passed disposable consolidation and identity tests, including a return pull. The revision above is the 0.0.9 baseline. No live migration or mixed-version installation was tested.
Linux: untested - no Linux runner used; verify Git identity, filesystem and runtime on the receiver.
Windows: unsupported - the local helper requires POSIX locking and filesystem semantics.

## native-transfers | platform | fetch-skill | fc9336c8b3f02e3e3639279d1c84d7a43747737f
Original: The prior helper used repository state and installed directory replacement during normal pulls.
Owner input: Share the changes Hermes itself can make. Use the real receiver API, ignore identical files quietly and do not introduce a force option.
Decision: Compare working files, apply only the supported delta through one native skill_manage call and recheck the resulting installation. Receiver policy owns version tracking.
Differences: Ordinary folder pulls include pending work, not Git history. Report unsupported changes and stop for required omissions, security checks, unresolved choices and oversized batches. A previous file transfer record, not Git ancestry, provides the merge base.
Return: Verify the other receiver has the native workflow before pulling the tested result. The peer supplies files read-only. No private baseline or approval travels with them.
macOS: partial - Hermes v1.1.1 exercised in disposable local profiles; no live peer or service test.
Linux: untested - verify native dispatcher, interpreter and filesystem behavior on a separate runner.
Windows: unsupported - the directory reader uses POSIX file descriptor operations.
