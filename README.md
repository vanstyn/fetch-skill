# fetch-skill

Compare and share locally developed Hermes skills with teammates or between your own agents. Pull an update, or combine two independently developed skills into one. No need to publish each skill.

Hermes agents refine their skills as they work. Sharing those informal improvements is a bit like bacteria exchanging genes: each agent can pick up a useful change while keeping its own setup.

## Installation

Paste this into Hermes chat:

```text
Install fetch-skill from https://github.com/vanstyn/hermes-skill-fetch-skill
using the built-in Skills Hub (vanstyn/hermes-skill-fetch-skill/).
Verify that scripts/launch.py is present and fetch-skill is available.
```

Or run this in a terminal:

```sh
hermes skills install vanstyn/hermes-skill-fetch-skill/
```

Keep the trailing `/`: the skill lives at the repository root. If a chat is already open, run `/reload skills` there.

Requires Python 3.11+ and modern Git, even for plain folders. Tested on macOS. See [setup and storage options](references/operations.md).

## Two ways to share an improvement

**Update an existing skill.** If both copies descend from the same Git history, the receiver can usually pull the newer commits or merge the two branches. Plain directories work too, with safeguards against replacing edits. You don’t need to configure Git or understand branches to use the ordinary file workflow.

**Create a skill from two designs.** They might have different names, or share a name but not a history. Ask Hermes to compare them first:

> Compare `daily-brief` here with `morning-notes` on `buildbox`. Show me how they differ, ask which behavior to keep, and let me choose the final name. Don’t install anything yet.

For example, one might send a report automatically while the other asks first. A clean file merge can still change who receives the report. Hermes should explain the difference, recommend a choice and let you choose either behavior, describe a third option, or stop. It should ask separately about renaming, keeping the originals, and changes outside the skill.

**Model choice matters.** For competing requirements, code changes or a migration, use a model with strong reasoning and code-review skills if available. Git can identify shared revisions; it cannot decide what a program should do. Review the proposed behavior and tests, especially with a smaller model. If the agent can’t explain a consequence, pause and supply instructions or bring the comparison to a stronger model. No model switch is automatic.

Build and test the combined result once. The other agent then pulls that result, reviews the decisions against its own installation and asks you about any local consequences. It does not repeat the merge. Update the receiving agent’s copy of `fetch-skill` **before** asking it to use the new workflow.

## Share a skill

- Point Hermes at a local directory or drop a copy in a shared folder. Include `SKILL.md` and its supporting files. Leave out credentials and runtime data.
- Share an internal Git URL such as `ssh://git@git.example.org/team/report-export.git`.
- Pull directly from another agent’s skills directory over SSH.

When teammates improve the same skill in parallel, keep a common Git history. Merge and test the changes on one agent, then have the others pull the result. Plain folders share snapshots but don’t establish which copy is newer.

## Use it in Hermes chat

> Compare `report-export` here with the copy on `buildbox`. What changed on each side?

> Pull `report-export` from `/shared/report-export`. Show me the dependencies and setup first.

> Merge both versions of `report-export` here, test the result, and give me a prompt to pull it back on `buildbox`.

The receiving agent reviews the changes and asks before applying them. It never pushes to another agent. For published skills managed by the Hermes Skills Hub, use `hermes skills install` and `hermes skills update`.

## What happens to my files and history?

The receiver checks who owns each directory before writing. One agent may keep a repository per skill while another tracks the whole library. For a local or SSH working directory, a scoped import reads just the selected skill without copying the parent’s history. A Git URL is different: Git can download the whole reachable history before extracting one subdirectory. Use a scoped directory source if you can’t share that history.

The receiving owner can keep the shared repository, rehearse replaying each skill’s history in a separate repository, start from current snapshots, give different instructions or decline. A pull never dismantles a library. Changing the parent repository requires a separate local migration, verified backups and a distinct decision about retirement.

A new installation normally uses plain files. Existing independent checkouts keep their history. Git is used internally even for file comparisons. If a new Git commit is needed, the receiver can use its native identity without a global setup step when Git permits that. A derived address can expose a login and hostname in shared history. Check what will travel before sharing a repository.

- [Compare and consolidate: decision points, commands and the return pull](references/consolidation.md)
- [Rehearse separating a shared library](references/library-split.md)
- [Handle divergent Git history and conflicts](references/reconciliation.md)
- [Review dependencies, permissions and data boundaries](references/decisions.md)

## Development

Henry Van Styn designed this software and directed its development. AI coding agents wrote the implementation under his direction.

`[AI]` marks agent-written changes. The commit’s `Co-Authored-By:` line repeats the agent and model shown in the Git committer field.

[MIT License](LICENSE)
