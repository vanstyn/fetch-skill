# Reconcile files on one receiver

Only a verified previous transfer establishes a common file baseline for this source and receiver. The private record is scoped to the source identity, path, selected repository ref and subtree where applicable, and destination. It stores source bytes for previously applied paths, not every coincidentally equal file and not a copy of the receiver’s merged result. Never edit the receipt to establish authority.

- Equal bytes and executable mode: no operation. A new incoming file can be added if the receiver has no competing version. No source change since the baseline: preserve local edits or local deletion.
- A change on only the source side can update an unchanged previously transferred file. A source removal can remove that same previously transferred file; a local-only addition stays local.
- Independent, nonoverlapping text edits can merge against a known baseline. A clean text result is not a behavior test. Review defaults, callers, configuration, permissions and tests.
- Conflicting edits, delete-versus-edit, uncertain ordering, opaque data or differing existing files without a baseline need review. No conflict markers in an installed skill. `inspect --review` shows a proposed source choice for conflicting paths, **not** an automatic resolution. Read `conflicts` and compare the originals too.

After reconciliation, recheck omitted and removed files against the merged instructions and requirements. Stop if a required file would be missing or stale, or if a merged edit cannot be represented. Count only the resulting native operations across the entire selection against the [single-batch cap](operations.md#the-native-boundary). Retained local edits and omitted optional changes do not consume operations. They do not relax the hard inventory limits.

For a chosen source resolution follow [pull](pull.md). To keep local behavior, leave the installation untouched or build a private draft with only the approved edits. Inspect the finished draft as a new `--source` and verify each conflict against the installed copy. Never apply the old plan to an edited draft. For independent implementations use [consolidation](consolidation.md). Keep all tests isolated until code is trusted. No Git checkout, automatic stash or direct filesystem replacement of the installed skill.

To share the tested result, let the **other** agent pull it. It may need a first-contact decision. The original receiver’s private merge baseline stays private. A new pull is not a push or authority to propagate a deletion elsewhere.
