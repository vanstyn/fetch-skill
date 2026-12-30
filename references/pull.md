# Pull on the receiving agent

A named request authorizes the ordinary transfer, not a library-wide action or a risk exception. For an ambiguous request compare first. Identify `S`, the receiving profile and the source using [operations](operations.md). Read [decision gates](decisions.md). Keep the source read-only.

```sh
python3 -I -B "$S/scripts/launch.py" inspect daily-brief --host desktop --review
python3 -I -B "$S/scripts/launch.py" pull daily-brief --host desktop --expect-plan "$ID"
```

Set `ID` to the fresh inspection’s `id` only after reviewing `rows`, the proposed files and any omitted changes. These are separate steps. Use the same source and selectors both times. A fresh `--expect-plan` guards against a changed plan, not a way to grant exceptions. Stop on any error or mismatch. A direct `pull NAME` does the routine inspection internally and may apply changes. `inspect`, `pull --dry-run`, `--review` and `--work-copy` are previews; the latter two provide private candidate files, not the raw source or permission to run scripts.

## Source forms

- `--source-agent coder` selects a named agent here. Add `--host desktop` for a remote agent. With an agent ID, `--hermes-home` is the base above `profiles/`. Keep the same selectors through inspection and pull. For example, `--host desktop --source-agent coder --hermes-home /srv/hermes` reads `/srv/hermes/profiles/coder/skills`. Replacing the profile or library invalidates the previous source identity; compare again.
- `--host desktop` uses the SSH login defaults and remote `~/.hermes`. Optional `--user alice --port 2222 --hermes-home /absolute/profile` selects a different account, port or profile. A compact working-directory locator needs an explicit user, e.g. `alice@desktop:~/shared/daily-brief`.
- `--source /shared/daily-brief` names a directory. A Hermes home or skills library lets the helper find siblings; an individual skill does not. See [shared directories](enclosed.md).
- For a repository use the complete clone locator, e.g. `https://github.com/OWNER/REPO.git`, `git@github.com:OWNER/REPO.git`, `ssh://user@host/path/repo.git` or `file:///absolute/repo`. No browser paths, tokens, plain HTTP or embedded passwords. A URL can fetch history into private scratch. It never imports that history into an installed skill.

For an ordinary Git URL request, `--ref REF` selects one committed snapshot for the named skill **and all available dependencies**. Check `source_revision` on inspection and repeat the selectors on pull. The default is `HEAD`; if the repository advertises `refs/heads/pull-skill/shared`, the helper uses that shared tip instead and rejects other branch choices. `--subdir PATH` narrows discovery to one skill, not its siblings. A snapshot does not authorize installing dependencies. The separate [`compare --history` diagnostic](compare.md) can examine dependencies at a different revision.

Working directories supply current content; Git ignore rules and branch names are not file-selection controls.

## Decisions

Before applying an exception, present the specific consequences and inspect the exact candidate. Once the owner has chosen it, use `pull NAME` with the same source, `--approve "$ID" --select NAME` and any necessary **reviewed** options. `--select` is a comma-separated list with no spaces. Include the requested root. For explicitly authorized library work inspect `--all` first and select exact names; no implicit blanket transfer. A review of one skill is not a decision about its siblings.

- `--confirm NAME` for each selected existing skill with changes or a flagged review. Not required for a routine named request without explicit selection.
- `--take-source NAME` **only** if the owner has reviewed and chosen the source version of every listed conflict for that skill, including removals. Also requires explicit selection and confirmation. For custom synthesis or retaining both see [reconciliation](reconciliation.md).
- `--accept-consolidation NAME` for an explicitly reviewed [combined result](consolidation.md). This never retires originals.
- `--accept-skips` only after reviewing all unresolved dependency edges and deciding what will remain pending. Never use this to omit a required file, bypass scan results or install unspecified dependencies.

The selected edits must fit in one native batch. Never run a second command to get around a rejection. See [results and recovery](operations.md#results-and-recovery). Report what was applied, what stayed local, any omitted changes and the remaining setup or tests. Keep account settings, credentials and runtime state separate. Use [provisioning](provision.md) only with appropriate authorization.
