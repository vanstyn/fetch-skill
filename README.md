# fetch-skill

Compare, pull and merge skills between Hermes agents. Start with a read-only comparison. If two skills do much the same job, even under different names, you can ask Hermes to work out where they overlap and help you combine them.

I run several Hermes agents. One learns a useful trick, another fixes an edge case, and pretty soon I don't want to overwrite either copy. I've mostly used `fetch-skill` to bring my own agents' skills back together. That's been working for me, so I'm sharing it.

**In development (`0.0.11`).** This project is new. So far, I've only tested it on macOS agents. Linux is untested. Native Windows isn't supported.

How well a merge works depends on how compatible the skills actually are and how well your model understands them. A plausible explanation and a clean Git merge can still produce the wrong behavior. Keep a backup, review the differences and test what matters to you. Sometimes the right answer is to keep both skills.

## Install

Install `fetch-skill` on the agent that will receive the changes. To pull a result back later, install it on the other agent too. You don't have to publish the skills you're exchanging.

For a first install, paste this into Hermes:

```text
Install fetch-skill from https://github.com/vanstyn/hermes-skill-fetch-skill
using the Skills Hub identifier vanstyn/hermes-skill-fetch-skill/.
If a copy already exists, stop and show me how it's managed first.
Verify that fetch-skill loads and its launcher can run compare --help.
```

Or, in a terminal:

```sh
hermes skills install vanstyn/hermes-skill-fetch-skill/
```

Keep the trailing `/`. The skill is at the repository root. Start a new chat, or use `/reload skills` where available. For this GitHub install, the Hub uses `hermes-skill-fetch-skill` as the package name. In chat, use **`fetch-skill`**.

The default location directly under the profile's skills directory is fine. A category such as `software-development` is optional. Leave existing installs where they are. Installing a second copy in a different folder can make the name ambiguous.

You'll need a working Hermes installation with Python 3.11+ in its runtime, modern Git (even for plain folders), and SSH access if you're pulling from another machine. See [runtime checks and setup](references/operations.md#runtime-and-scope).

## Try a comparison first

Name the skill in your request so Hermes doesn't have to infer which workflow you want. For the most explicit route, start the message with `/fetch-skill`. The rest is a request to the agent, not a shell command.

```text
/fetch-skill Compare report-export here with report-export on buildbox.
What changed on each side? Don't install anything.
```

Replace `buildbox` with an SSH host you can reach from the receiving machine. You can also use ordinary language:

> Use `fetch-skill` to pull `report-export` from `buildbox` over SSH. Check dependencies and show me the plan before changing anything.

> Use `fetch-skill` to compare my `report-export` with the copy at `/shared/report-export`. Tell me if either has changes I'd lose.

> Use `fetch-skill` to inspect `report-export` from `https://git.example.org/team/report-export.git`. Show me what would be installed and what I'd need to configure here.

## Two kinds of merge

**Two copies with shared Git history.** If the receiver has an independent checkout, `fetch-skill` can tell which commits each side has. It prefers a fast-forward. If both changed, it can try a Git merge in a private workspace. A conflict stops installation. You can ask Hermes to help resolve it there, test the result and show you the proposed changes before you approve them.

**Two implementations of the same idea.** Names and version numbers don't establish that one should replace the other. An optional library comparison can suggest pairs based on shared commits, identical scripts or matching instructions. Those are clues. You can also name a pair directly, even if they share no files or history.

> Use `fetch-skill` to compare `daily-brief` here with `morning-notes` on `buildbox`. Read both implementations. Explain where they overlap, what each does differently and what I'd lose by combining them. Ask me before making changes.

For example, suppose both prepare a morning report:

| Behavior | `daily-brief` | `morning-notes` | What to decide |
|---|---|---|---|
| Delivery | Shows a preview | Sends immediately | Should sending require confirmation? |
| Retry | Stops on error | Repeats the whole job | Could a retry send the report twice? |
| Scheduling | Runs on request | Runs every weekday | Is there already a scheduled job on this machine? |

You might answer:

> Use `fetch-skill` to draft a new skill called `briefing`. Keep the preview. Retry report generation, but never retry delivery. Ask before sending. Leave both originals and the schedule alone. Show me how you tested that declining sends nothing.

This is a **heuristic comparison**. The scripts gather evidence, check files and history, and prepare a private draft. The model running Hermes reads the instructions, code and tests, explains the tradeoffs and implements the choices you approve. The scripts don't decide what the two skills mean or whether the result is correct. For substantial differences, use a model you trust for reasoning and code review. If it can't explain how a side effect is controlled, pause there.

Build and test the combined skill on one agent. Once you approve and install it, ask the other agent to pull that result rather than merge everything a second time. Each receiver reviews its own settings, dependencies and any changes outside the skill. See the [worked consolidation and return pull](references/consolidation.md).

## What gets transferred

- The receiver pulls selected skills. `fetch-skill` never pushes to a peer or mirrors an entire profile. Keep credentials, private data and machine-specific setup local.
- A new install normally uses ordinary files. You can request a separate Git repository. Plain folders provide snapshots, not proof of which copy is newer. Updates need a verified baseline. Uncommitted work normally stops a transfer for review.
- A scoped pull from a local or SSH working directory can take one skill from a shared repository without fetching its parent history. A Git URL can bring in the full reachable history, including deleted material. Check what you're allowed to share first.
- A shared library stays intact. You can separately [rehearse splitting a linear history by skill](references/library-split.md) or start from fresh snapshots. Neither a pull nor a rehearsal retires the parent repository.

[Comparison details](references/comparison.md) · [Git conflicts](references/reconciliation.md) · [Trust and dependencies](references/decisions.md) · [Storage and recovery](references/operations.md)

## Upgrade fetch-skill

Use the method that owns the installed copy. Don't run the install command again over a Git checkout.

**Skills Hub:** check and update this package by its registered name:

```sh
hermes skills check hermes-skill-fetch-skill
hermes skills update hermes-skill-fetch-skill
```

Hermes can edit installed skills as it learns. The Hub normally skips locally edited packages rather than merging them. Preserve and review those edits before replacing anything. `fetch-skill` doesn't take over Hub updates. If you only want to use the published copy, you can block agent edits with `hermes curator lock fetch-skill`. You can still update an otherwise unmodified Hub copy yourself.

**Standalone Git checkout:** from the skill directory, check `git status -sb` and `git remote -v`. If the checkout is clean and tracks the intended upstream branch, use `git pull --ff-only`. If it has diverged or has no upstream, stop and compare before deciding what to keep.

## Development

Henry Van Styn designed this software and directed its development. AI coding agents wrote the implementation under his direction.

`[AI]` marks agent-written changes. The commit's `Co-Authored-By:` line repeats the agent and model shown in the Git committer field.

[MIT License](LICENSE)
