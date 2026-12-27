# fetch-skill

Use `fetch-skill` to compare and merge skills between Hermes agents. You can pull a skill as it is, bring together changes to two copies, or ask your model to help combine **independently written skills with different names**.

I run several Hermes agents. One learns a useful trick, another fixes an edge case, and pretty soon I don't want to overwrite either copy. I've mostly used `fetch-skill` to bring my own agents' skills back together. That's been working for me, so I'm sharing it.

**Why “fetch”?** You run it on the agent that should receive the changes. If your laptop pulls a skill from your desktop, the comparison and any merge happen on the laptop. `fetch-skill` never pushes changes back. That way, you can review what will change on each machine before you approve it.

**In development (`0.0.11`).** This is new. I've only tested it on macOS agents so far.

## Install

Choose **one** method on the receiving agent. Keep the trailing `/` in `vanstyn/fetch-skill/`. If you already have a copy, [check for updates](#upgrade-fetch-skill) instead of installing a second one.

### Terminal

At your shell prompt, outside a Hermes chat, run:

```sh
hermes skills install vanstyn/fetch-skill/
```

Review the scan results and confirm the installation.

### Hermes CLI

If you've already started `hermes` in a terminal and you're at its **chat prompt**, enter:

```text
/skills install vanstyn/fetch-skill/
```

### Hermes Desktop

The Desktop app doesn't accept `/skills install` in chat. If your agent has terminal access, paste this as a **normal message**:

```text
Please install fetch-skill in this chat's active Hermes profile.
If a copy already exists, stop and tell me where it is.
Otherwise, run `hermes skills install vanstyn/fetch-skill/` in the terminal
and verify that fetch-skill is enabled.
```

If the agent can't run the command or complete the confirmation, use the [Terminal instructions](#terminal) with the same Hermes profile.

## Start with a comparison

Start a new chat if Hermes doesn't see the skill yet. Use `fetch-skill` by name in your requests. By default, it brings skills over as ordinary files. You don't have to set up version tracking.

Suppose `daily-brief` on your laptop and `morning-notes` on your desktop both prepare a morning report. You like parts of each. On the laptop, try:

> Use `fetch-skill` to compare `daily-brief` here with `morning-notes` on `desktop`. What do they have in common? What would I lose if I replaced one with the other? Don't change either one.

Replace `desktop` with a host you can reach over SSH. The other agent doesn't need `fetch-skill` just to be a source. You can also compare a local or mounted folder, or pull from a repository URL. Your own skills don't have to be public.

The scripts compare files and check dependencies. **The model running Hermes tries to understand what each skill does.** It reads the instructions, follows the code and looks at any tests. It should explain where the behaviors overlap, where they conflict and what each choice would mean. For example:

| Behavior | `daily-brief` | `morning-notes` | What to decide |
|---|---|---|---|
| Delivery | Shows a preview | Sends immediately | Should sending require confirmation? |
| Retry | Stops on error | Repeats the whole job | Could a retry send the report twice? |
| Scheduling | Runs on request | Runs every weekday | Is there already a scheduled job on this machine? |

If you don't know the other skill's name, you can ask `fetch-skill` to compare both libraries. Shared scripts, matching instructions or common history can suggest a pair. These are clues, not permission to replace anything.

## Merge the behavior you want

For two versions of the same skill, Hermes can try to reconcile the changes. When the skills evolved independently, you may be designing a new skill together. Hermes should ask which behaviors to keep, what to call the result and what to do with the originals. You can pick one implementation, mix parts of both, suggest another approach or leave them separate.

For the morning report, you might say:

> Use `fetch-skill` to draft a new skill called `briefing`. Keep the preview. Retry report generation, but never retry delivery. Ask before sending. Leave both originals and the schedule alone. Show me how you tested that declining sends nothing.

Hermes works on a private draft on **this agent**. It tries to turn your decisions into updated instructions, scripts, documentation and tests. Review the draft and ask what it tested and what it couldn't verify. Approving a design doesn't approve installation, changes to schedules or removal of the originals.

**For a complicated merge, use a strong reasoning model that can review code.** Comparing file contents is straightforward. Judging whether two behaviors fit together is heuristic. A model can describe both skills convincingly and still miss that retrying the report also sends a second email. Results depend on how compatible the skills really are and how well the model understands them. Keep a backup and test the behavior you care about. Sometimes it's better to keep both.

To use the result on both machines, merge once and test on each. After installing `briefing` on the laptop, switch to the desktop and ask:

> Use `fetch-skill` to pull `briefing` from `laptop`. Check whether my existing weekday schedule would send the same report twice. Show me the plan before installing.

The desktop pulls the finished skill rather than repeating the merge. See the [worked example](references/consolidation.md) for the full process.

## Other requests to try

```text
/fetch-skill Compare report-export here with the copy at /shared/report-export.
Show me the differences without installing anything.
```

> Use `fetch-skill` to pull `report-export` from `desktop` over SSH. Check what else it needs and show me the plan before changing anything.

> Use `fetch-skill` to inspect `report-export` from `https://git.example.org/team/report-export.git`. What would I need to configure here?

A comparison leaves both installations alone. A pull checks the proposed changes and dependencies before asking for approval. If local edits might be lost or the starting point is unclear, stop and review the differences. `fetch-skill` doesn't mirror your profile. Keep credentials, private data and settings specific to each machine out of the files you share.

## Requirements and troubleshooting

- **Runtime:** Hermes with Python 3.11 or later. For a direct connection to another machine, you also need SSH access. See [runtime checks and setup](references/operations.md#runtime-and-scope).
- **Platforms:** Tested on macOS agents only. Linux, including Linux under WSL, is untested. Native Windows can't run the current pull code: it uses Python's Unix-only [`fcntl`](https://docs.python.org/3/library/fcntl.html) for locking and checks Unix file ownership and permissions.
- **Do I have to track my skills with Git?** No. New skills normally install as ordinary files. You don't have to create a repository, configure an author or learn Git commands for a normal file transfer.
- **What if Git isn't installed?** The Skills Hub can download `fetch-skill` from GitHub without the `git` program. The skill itself needs Git behind the scenes, even for plain folders. If Hermes can't find Git, the comparison stops and the pull is blocked. If you see `git config: FileNotFoundError`, ask Hermes to check whether it can run `git --version`. Install Git or make it available to Hermes, then retry.

## Upgrade fetch-skill

For any of the Hub installs above, run these at the **terminal shell prompt** in the same profile:

```sh
hermes skills check fetch-skill
hermes skills update fetch-skill
```

The Hub updates the package without merging your edits. If Hermes has changed your copy, review and preserve those changes before replacing it. To prevent agent edits, you can run `hermes curator lock fetch-skill`. Leave existing installs in their current folder, whether at the root of your skills directory or in a category.

<details>
<summary>Optional: keeping version history and managing existing checkouts</summary>

If you already track a skill, `fetch-skill` keeps that arrangement. For a new skill, you can ask for an independent repository. With shared history it prefers a fast-forward and can try a merge in private if both sides changed. A conflict stops installation. For plain files, updates need a verified starting point. File differences alone don't prove which copy is newer.

A scoped pull from a local or SSH directory can take one skill from a shared library without copying its parent history. A repository URL can bring in all reachable history, including deleted material. Check what you're allowed to share first. You can separately [rehearse splitting a shared library](references/library-split.md) without retiring the original.

If you installed `fetch-skill` itself as a standalone checkout, check `git status -sb` and `git remote -v` there. Use `git pull --ff-only` only with a clean checkout tracking the intended upstream branch. If the histories differ, compare before deciding what to keep.

[Comparison details](references/comparison.md) · [Git conflicts](references/reconciliation.md) · [Trust and dependencies](references/decisions.md) · [Storage and recovery](references/operations.md)

</details>

## Development

Henry Van Styn designed this software and directed its development. AI coding agents wrote the implementation under his direction.

`[AI]` marks agent-written changes. The commit's `Co-Authored-By:` line repeats the agent and model shown in the Git committer field.

[MIT License](LICENSE)
