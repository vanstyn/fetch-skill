# fetch-skill

Use `fetch-skill` to pull a skill from another Hermes agent, a folder or a repository into the agent you're using now.

I run several Hermes agents. Usually I just want a change I made on one machine to be available on another. Sometimes both agents have improved the same skill and I want to keep parts of each version. I've been using `fetch-skill` to bring my own copies back together, so I'm sharing it.

**In development (`0.0.12`).** This is new. I've only tested it on macOS agents so far.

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

## Pull a skill

Say you improved `daily-brief` on your desktop and want the update on your laptop. Open a Hermes chat **on the laptop** and ask:

> Use `fetch-skill` to pull `daily-brief` from `desktop`.

Replace `daily-brief` with your skill's name and `desktop` with the SSH host name or alias your laptop uses. SSH between agents is the main use case I had in mind. The desktop doesn't need `fetch-skill` just to supply a skill. If Hermes doesn't see `fetch-skill` after installation, start a new chat.

**Asking for the pull is enough.** `fetch-skill` checks your copy and its dependencies first. If there's no decision to make, it finishes the pull without asking you to approve it again.

- **Already up to date?** If the skill and its dependencies match, there's nothing to install.
- **New skill or straightforward update?** Hermes installs or updates the skill here, checks the result and tells you what changed. New skills normally arrive as ordinary files.
- **Both copies changed?** If the changes fit together cleanly and there's no choice about behavior, Hermes can merge them here. If they conflict, it explains the difference, recommends an option and asks what you want to keep. You can suggest your own solution or leave the copies alone.

A request for one skill doesn't authorize replacing uncommitted work, adding other skills or changing which account a skill uses. If there's a problem, Hermes should tell you exactly what needs attention. If you only want to see what would happen, ask it to **compare** instead of pull.

You can also give it a local or mounted directory, a GitHub repository or another supported repository URL:

> Use `fetch-skill` to pull `daily-brief` from `/shared/daily-brief`.

> Use `fetch-skill` to pull `daily-brief` from `https://github.com/OWNER/daily-brief.git`.

If you run the helper directly, `pull NAME` can now install immediately. Older versions only showed a plan. Use `inspect NAME` or `pull NAME --dry-run` for a preview.

## Why “fetch” rather than “pull”?

I borrowed the distinction from Git. `git fetch` brings in the other side's changes so you can compare them without changing your current branch. `git pull` goes a step further and tries to integrate them, for example by fast-forwarding or merging.

I called it `fetch-skill` because you can stop at the comparison. Ask it to **compare** and neither installed copy changes. Ask it to **pull** and it applies the update or merges the changes on the agent you're using. Either way, the transfer goes in one direction. It never pushes anything back to the source.

## Get the merged version back to the other agent

Suppose your desktop added a weather forecast and your laptop added a calendar summary. You kept both and tested the merged `daily-brief` on the laptop. **The desktop still has its original copy.**

To get the merged version there too, reverse the direction. Open a Hermes chat **on the desktop** and ask:

> Use `fetch-skill` to pull `daily-brief` from `laptop`.

The desktop now needs `fetch-skill` and SSH access to the laptop. The same rule applies on the return trip: a straightforward update needs no second yes. Check that the report includes both the forecast and the calendar. The idea is to merge once and pull the tested result back, not to have two agents independently work out the same merge. If the desktop has changed again, Hermes checks those differences before updating it.

## When you want more control

You can tell Hermes what matters to you right in the request. For example, to see the differences without changing anything:

> Use `fetch-skill` to compare `daily-brief` here with the copy on `desktop`. Show me what changed and leave both copies alone.

For a GitHub comparison, you can also use the slash command in chat. Replace `OWNER` with the repository owner's name:

```text
/fetch-skill compare daily-brief https://github.com/OWNER/daily-brief.git
```

Or give it a specific rule for the merge:

> Use `fetch-skill` to pull `daily-brief` from `desktop`. Keep my calendar summary and add the forecast. If the weather service is down, I still want the rest of the report.

### How this differs from a normal install

If you just want a published skill as its author ships it, the usual Hermes installer is often enough. Here's when I reach for `fetch-skill` instead:

1. **The skill doesn't need a release.** You can pull directly from another agent's private skills directory. You don't have to publish the skill to a hub or package it for distribution.
2. **You can ask for a merge based on what the skills do.** The scripts compare files, dependencies and available history. The model running Hermes reads the instructions, code and tests to work out how each copy behaves. It can suggest how to combine them, then try to implement and test the choices you make. A clean file merge alone can't tell you whether a failed forecast will also suppress your calendar summary.

## Combine skills with different names

Two agents may have learned to do the same job independently. Suppose your laptop has `daily-brief` and your desktop has `morning-notes`. On the laptop, ask:

> Use `fetch-skill` to compare `daily-brief` here with `morning-notes` on `desktop`. What do they have in common? What would I lose if I replaced one with the other? Don't change either one.

Here's the kind of comparison to look for:

| Behavior | `daily-brief` | `morning-notes` | What to decide |
|---|---|---|---|
| Delivery | Shows a preview | Sends immediately | Should sending require confirmation? |
| Retry | Stops on error | Repeats the whole job | Could a retry send the report twice? |
| Scheduling | Runs on request | Runs every weekday | Is there already a scheduled job on this machine? |

If you don't know the other skill's name, you can ask `fetch-skill` to compare both libraries. Similar instructions or shared code can suggest a match. You decide whether the skills belong together.

### Merge the behavior you want

You may be designing a new skill together. Hermes should ask which behaviors to keep, what to call the result and what to do with the originals. You can give it your own answer:

> Use `fetch-skill` to draft a new skill called `briefing`. Keep the preview. Retry report generation, but never retry delivery. Ask before sending. Leave both originals and the schedule alone. Show me how you tested that declining sends nothing.

Hermes works on a private draft on this agent. It tries to turn your decisions into updated instructions, scripts, documentation and tests. Review the draft and ask what it couldn't verify. Approving a design doesn't approve installation, changes to schedules or removal of the originals. Once you've approved and tested `briefing`, the other agent can pull it by its new name. See the [worked example](references/consolidation.md).

**For a complicated merge, use a strong reasoning model that can review code.** This kind of comparison is heuristic. A model can describe both skills convincingly and still miss that retrying the report also sends a second email. Results depend on how compatible the skills really are and how well the model understands them. Keep a backup and test the behavior you care about. Sometimes it's better to keep both.

## Requirements and troubleshooting

`fetch-skill` transfers the selected skills, not your entire profile. Keep credentials, private data and machine-specific settings out of the files you share.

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
