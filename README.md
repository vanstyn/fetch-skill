# fetch-skill

Compare and sync locally developed Hermes skills with teammates or between your own agents. No need to publish each skill.

Hermes agents refine their skills as they work. Sharing those informal improvements is a bit like bacteria exchanging genes: each agent can pick up a useful change while keeping its own setup.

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

## Install fetch-skill

Copy this repository’s reviewed files into `fetch-skill/` under your active Hermes profile’s `skills/` directory. Run `/reload skills` in Hermes.

Requires Python 3.11+ and modern Git, even for plain folders. Tested on macOS. See [setup and storage options](references/operations.md).

## Development

Henry Van Styn designed this software and directed its development. AI coding agents wrote the implementation under his direction.

`[AI]` marks agent-written changes. The commit’s `Co-Authored-By:` line repeats the agent and model shown in the Git committer field.

[MIT License](LICENSE)
