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