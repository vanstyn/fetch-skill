# Reading a comparison

Here is the agent running the comparison, peer is the supplied source. The ordinary comparison is file-based, including non-manageable differences such as README changes. It is deliberately broader than what a native pull can apply. Inspect before describing the actual set of edits.

- `IDENTICAL` means the bounded inventories agree, including executable flags. `DIFFERENT` does not say which version is newer. Never infer order from dates, size, a version string or a matching name.
- `LOCAL_ONLY` or `REMOTE_ONLY` means one side is absent in the selected scope. Check visibility, ownership and category before calling the skill missing. An incomplete or ambiguous result (`STOP`, `UNKNOWN`) needs investigation, not a replacement.
- Read dependency edges and `counts` across the whole inspected graph. Differences in unrelated siblings do not authorize expanding a pull. A setup requirement is not a redesign request. Separate recorded platform claims from runtime tests.
- `--history` reports Git relationships separately. Local-only commits mean here is ahead only if there is a common base and no peer-only commits. Two nonzero counts indicate divergence; equal files do not prove equal history. A Git diagnostic cannot see the peer’s unsaved buffer and may omit working changes. It never runs a checkout or merge in an installed skill. Fresh file evidence is decisive for transfer.

## Cross-name review: rename or independent designs?

Use `compare LOCAL --source-name REMOTE --host HOST --review`. Check the declared names, purposes, defaults, external effects, state formats, error handling, affected callers, permissions and tests. Read both implementations and state which claims are tested, inferred or unknown. A common file or a `possible_matches` hint is not proof of a rename. Present **behavior | here | there | consequence**. Let the owner choose whether the objectives are compatible, which rules to keep, what to call the result and what must remain untouched. See [consolidation](consolidation.md).

For two revisions of a single skill, follow [reconciliation](reconciliation.md). A clean merge combining two retry loops might send twice. Test the negative case as well as the successful one. Only one receiver designs the result. The other agent can then pull it back after review.
