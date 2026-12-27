# Supplemental files outside Git

Prefer a reviewed upstream commit. Use `--extra` only for implementation files authorized for **reading and redistribution**. Treat these files as shared, not private: even a file-only import can later be committed to a library and passed to another peer. Never nominate credentials, private adapters, accounts, captures, logs or runtime data. If the file might be sensitive, stop for review on the source **before** naming it, even for inspection.

## Inspect first, then nominate each file

Use the trusted receiver's launcher and the same source and scope throughout. For example, with `S` set to this skill's installed directory:

```sh
python3 -I -B "$S/scripts/launch.py" inspect example --host peer-mac
python3 -I -B "$S/scripts/launch.py" inspect example --host peer-mac \
  --extra example:assets/guide.txt --extra example:scripts/render.py --review
```

For a local checkout replace `--host peer-mac` with `--source /absolute/physical/path/to/example`. The first inspection reports `outside_git.untracked` and `outside_git.ignored` for reachable Git checkouts, including ordinary dirty checkouts when possible. These are filtered **names**, not content or a safe-to-copy list. Caches and potentially sensitive or unsupported names are omitted. An empty list does not certify a clean or non-sensitive tree. Untracked changes block by default; ignored files are not imported by default.

A tracked `references/supplements.json` may declare requirements, for example `{"schema":1,"required":["assets/guide.txt"]}`. A missing requirement blocks the candidate. The declaration never grants permission to read a file. Supply one literal `--extra NAME:relative/path` per reviewed missing file. A directory, pattern or blanket exception is not supported.

The second inspection **reads** the nominated files. Review the candidate and `supplements` entries (digest, size, executable bit), dependencies, destination collisions and provenance. After explicit approval of that plan and its exceptions, repeat the exact nominations with the new plan ID:

```sh
python3 -I -B "$S/scripts/launch.py" pull example --host peer-mac \
  --extra example:assets/guide.txt --extra example:scripts/render.py \
  --approve "$PLAN_ID" --select example --confirm example
```

Verify each nominated path, digest and executable bit against the plan. For ordinary files or a shared library, check `snapshot` equals `installed_snapshot`. The transfer creates no Git checkout or commit there. Review any shared-library changes with its owner before staging or committing. A supplement can make `content_equal` false because the package now includes more than the source commit. Repeat required nominations on later pulls. For an independent Git installation, verify the receiver's supplemental commit, clean status and source-tip ancestry. An identical repeat should not add a commit. A different existing file requires reconciliation, not an overwrite. Never change ignore rules, stage on the sender or hide other edits to make a transfer pass.

## Limits and failure handling

- The source must be a standalone local or SSH Git checkout on its active ordinary branch at `HEAD`. The receiver independently chooses its layout as described in `operations.md`. No Git-only URL, plain tree, subtree, detached HEAD, alternate ref or shared/local adaptation. Use physical paths. Staged changes, unstaged tracked edits, other untracked changes (even omitted names) and unsupported repository states still block.
- Use regular, single-link UTF-8 text files. Use simple ASCII path components starting with a letter, digit or underscore; internal spaces, dots, pluses, underscores and hyphens are supported. Quote arguments containing spaces. No hidden components, traversal, nested repositories, linked ancestors, special files, binary data or sensitive paths. Use names representable in standard `ustar`.
- Inventory uses NUL-delimited `git ls-files` with optional Git locks off; at most 2,000 non-cache entries and 2 MiB of names per checkout. Reading selected files needs POSIX shell utilities, `find`, `wc` and a tar supporting `--format=ustar --no-recursion` on the source. No remote Python or Hermes is required. Only the exact requested paths are archived. The receiver bounds the stream, validates archive entries without extracting them and applies the normal content policy. The complete skill still has the 2,000-file / 32 MiB limits.
- Quiesce writers and use trusted hosts. Name inventories, selected modes and content hashes are checked around the Git transfer and before publication. This is not a filesystem lock or a sandbox against a malicious host. A failure, changed source or changed plan requires fresh inspection and approval. Never retry by copying a whole directory.
