"""Plan native skill operations over immutable in-memory snapshots."""

import re
import shlex
from itertools import islice

import supplements
from engine import Stop, check, validate
from sources import name_ok

_DEFAULT_DIRS = {"scripts", "references", "templates", "assets"}
_SCRIPT_SUFFIXES = (
    ".py",
    ".sh",
    ".bash",
    ".zsh",
    ".js",
    ".mjs",
    ".ts",
    ".rb",
    ".pl",
    ".ps1",
)
_INTERPRETERS = {"python", "python3", "bash", "zsh", "sh", "node", "ruby", "perl"}
_HEAD_LIMIT = 2048
_PROMPT = re.compile(r"[ \t]*\$[ \t]+")
_COMMAND = re.compile(
    r"(?:^|(?<=[\s`*>(:;&|]))"
    r"(?:(?P<verb>run|execute|exec|source)|use|(?P<join>then|and|or))[:,]?[ \t]+"
    r"|(?P<direct>^(?:[-*>][ \t]+)?|(?<=[;&|]))[ \t]*"
    r"|(?<=[`*>(:])[ \t]*|(?<=[.?!,])[ \t]+|(?<!\S)(?=\$[ \t])",
    re.IGNORECASE,
)
_ESCAPED_OR_QUOTED = r"""(?:\\.|'[^'`]*'|"(?:\\.|[^"`\\])*")"""
# Recognize the (possibly empty) prefix before skipping a quoted program.
# Both the boundary scan and the command scan skip quoted argument text.
_BOUNDARY = re.compile(
    rf"(?P<option>(?<!\S)--?[\w-]+[ \t]+)?(?P<prefix>{_COMMAND.pattern})"
    rf"|{_ESCAPED_OR_QUOTED}|(?P<end>`|[;&|]+)"
    r"|(?P<prose>[.!?](?=\s))",
    re.IGNORECASE,
)
_EXAMPLE = re.compile(
    r"^(?:[-*>#]+\s*)?(?:for example\b|examples?\s*(?::|$)|e\.g\.)[,: \t]*",
    re.IGNORECASE,
)
_SAMPLE_PREFIX = re.compile(
    r"(?:(?:run|execute|exec|source|use):?[ \t]+)?(?:\$[ \t]+)?"
    r"(?P<inline>`[^`]+`)?",
    re.IGNORECASE,
)
_SAMPLE_PROGRAM = re.compile(rf"""(?:[^`\s;&|'"\\]|{_ESCAPED_OR_QUOTED})+""")
_REQUIRED_RUNTIME = (
    "native skills cannot apply a required runtime file change; review separately"
)


def _script_argument(command, lexer):
    args = islice(lexer, 32)
    if command.startswith("python"):
        values, no_script = "WX", "cm"
    elif command in {"sh", "bash", "zsh"}:
        values, no_script = "oO", "cs"
    else:
        values, no_script = "", "e"
    for arg in args:
        if arg == "--":
            return next(args, None)
        if not arg.startswith("-"):
            return arg
        if arg == "-" or arg in {"--eval", "--print"}:
            return None
        if arg.startswith("--"):
            if arg in {"--check-hash-based-pycs", "--rcfile", "--init-file"}:
                next(args, None)
            continue
        # A value-taking flag ends a cluster: -IWignore or -IW "ignore".
        for i, flag in enumerate(arg[1:], 2):
            if flag in no_script:
                return None
            if flag in values:
                if i == len(arg):
                    next(args, None)
                break
    return None


def _command_head(line, head, end):
    text = line[head : min(end, head + _HEAD_LIMIT)]
    lexer = shlex.shlex(text, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    program = next(lexer, "").rstrip(":")
    return program, program.rpartition("/")[2].lower(), lexer


def _prose_boundary(line, match, *, sample):
    """End a sample at the next prefix; require a clear new head in prose."""
    head = match.end()
    if not match["join"]:
        # A bare dollar in an argument list is not a prompted command.
        return sample or bool(match["prefix"] and _PROMPT.match(line, head))
    if prefix := _COMMAND.match(line, head):
        return not prefix["join"]  # In 'and then', test the last join.
    if match["option"]:  # The join word can itself be an option value.
        return False
    try:
        _, command, _ = _command_head(line, head, len(line))
    except ValueError:
        return False
    return command in _INTERPRETERS


def _command_ends(line, sample_end=0):
    """Scan once; a sentence break in inline code is just argument text."""
    inline = False
    for match in _BOUNDARY.finditer(line, sample_end):
        if match["end"] == "`":
            inline = not inline
        if match["end"] or (not inline and match["prose"]):
            yield match.start()
        elif (
            not inline
            and match["prefix"] is not None
            and _prose_boundary(line, match, sample=bool(sample_end))
        ):
            yield match.start("prefix")
    yield len(line)


def _sample_end(line):
    prefix = _SAMPLE_PREFIX.match(line)
    start = prefix.end()
    if prefix["inline"]:
        return start
    # Never start the boundary scan inside a quoted or truncated program.
    if program := _SAMPLE_PROGRAM.match(line, start, start + _HEAD_LIMIT):
        end = program.end()
        if end == len(line) or line[end].isspace() or line[end] in "`;&|":
            return next(_command_ends(line, sample_end=end))
    return 0


def _command_lines(instructions):
    lines = map(str.strip, instructions.splitlines())
    example = False
    for line in lines:
        if not line:
            continue
        if example and (opening := re.match(r"`{3,}|~{3,}", line)):
            # Suppress only a complete block immediately after a standalone label.
            fence = opening[0]
            pending = [line]
            for content in lines:
                if content.startswith(fence) and not content.strip(fence[0]):
                    break
                pending.append(content)
            else:
                yield from pending
            example = False
            continue
        example = _EXAMPLE.fullmatch(line)
        # Skip just the leading sample command or closed inline code span.
        if label := _EXAMPLE.match(line):
            line = line[label.end() :]
            if line.count("`") % 2 == 0:
                line = line[_sample_end(line) :].lstrip()
        yield line


def _command_arguments(line):
    """Only inspect command heads. Never expand or run peer text."""
    ends = _command_ends(line)
    end = next(ends)
    consumed = 0
    for match in _BOUNDARY.finditer(line):
        if match["prefix"] is None or match.start("prefix") < consumed:
            continue
        head = match.end()
        if line.startswith("`", head):
            head += 1
        # Recognize a literal prompt before shlex strips quotes or escapes.
        if prompt := _PROMPT.match(line, head):
            head = prompt.end()
        while end < head:
            end = next(ends)
        if head == end:
            continue
        try:
            program, command, lexer = _command_head(line, head, end)
            local = _local_script(program)
            direct = (
                prompt or match["direct"] is not None or (consumed and match["join"])
            )
            # A skill's own scripts/node is a program, not a Node wrapper.
            if command in _INTERPRETERS and not (local or "").startswith("scripts/"):
                arg = _script_argument(command, lexer)
            elif match["verb"] or (direct and local and "/" in program):
                arg = program
            else:
                continue
        except ValueError:  # Incomplete quoting isn't a literal command.
            continue
        # Names in option values and output arguments aren't new invocations.
        consumed = end
        if arg:
            yield arg.rstrip(".,:")


def _invocations(instructions, *, local_only=False):
    for line in _command_lines(instructions):
        for arg in _command_arguments(line):
            if path := _local_script(arg):
                yield path
            elif not local_only:
                yield arg


def _local_script(arg):
    # Without inventory evidence, require an explicit skill-relative path,
    # a conventional runtime directory or a literal script filename.
    for root in ("./", "${HERMES_SKILL_DIR}/", "$HERMES_SKILL_DIR/"):
        if arg.startswith(root):
            arg = arg[len(root) :]
            break
    else:
        if not (
            arg.startswith(("scripts/", "bin/"))
            or "/" not in arg
            and arg.lower().endswith(_SCRIPT_SUFFIXES)
        ):
            return None
    if re.fullmatch(r"[\w. /+-]+", arg) and not {"", ".", ".."}.intersection(
        arg.split("/")
    ):
        return arg
    return None


def _runtime_reference(path, instructions, invoked=None):
    """Conservative literal references, not every documentation mention or basename."""
    # Quoting can split a single literal path, as in "bin"/tool.
    if path in (invoked if invoked is not None else _invocations(instructions)):
        return True
    if path not in instructions:
        return False
    # Match the package-relative path, not a suffix of another script's name.
    literal = (
        r"(?<![\w./-])(?P<root>\./|\$\{?\w+\}?[\"']?/)?"
        + re.escape(path)
        + r"(?![\w/-]|\.\w)"
    )
    for match in re.finditer(literal, instructions):
        if path.startswith("scripts/") or path.lower().endswith(_SCRIPT_SUFFIXES):
            return True
        if match["root"] and not path.lower().endswith((".md", ".rst")):
            return True
        context = instructions[max(0, match.start() - 256) : match.start()]
        if re.search(
            r"\b(?:run|execute|exec|source|load|require[ds]?)\b[:\s`'\"]*$",
            context,
            re.IGNORECASE,
        ):
            return True
    return False


def _text(data):
    if b"\0" in data:
        return None
    try:
        return data.decode()
    except UnicodeDecodeError:
        return None


def _classify(path, old, new, native):
    """Return the new text (None for removals) or a reason to keep the receiver file."""
    if path != "SKILL.md":
        declared = getattr(native, "ALLOWED_SUBDIRS", None)
        directories = _DEFAULT_DIRS if declared is None else declared
        if "/" not in path or path.partition("/")[0] not in directories:
            return None, "unsupported native skill path"
        # Outside the supported directories is a capability gap. Inside them,
        # a native refusal is a hard stop, never permission to skip or retry.
        validator = getattr(native, "_validate_file_path", None)
        if declared is not None and validator is not None:
            check(
                validator(path, writing=new is not None) is None,
                "native skill file validator refused the operation",
            )
    # The receiver must view the current bytes as text even for removals.
    if old and _text(old[1]) is None:
        return None, "receiver file is not UTF-8 text"
    if new is None:
        return None, None
    executable, data = new
    if executable != (old[0] if old else False):
        return None, "native writes cannot set or change executable mode"
    if path != "SKILL.md" and len(data) > native.MAX_SKILL_FILE_BYTES:
        return None, "exceeds native file byte limit"
    text = _text(data)
    if text is None:
        return None, "incoming file is not UTF-8 text"
    if len(text) > native.MAX_SKILL_CONTENT_CHARS:
        return None, "exceeds native character limit"
    return text, None


def check_controls(source, result):
    """Peer rules are mandatory, including their exact bytes and mode."""
    for path, value in source.items():
        folded = path.casefold()
        if folded in supplements._CONTROL:
            check(path == folded, "case alias for required control file: " + folded)
        elif not (
            folded.startswith("references/supersedes/") and folded.endswith(".json")
        ):
            continue
        check(result.get(path) == value, "required control file missing or changed")


def check_skips(warnings, desired):
    instructions = _text(desired["SKILL.md"][1])
    check(instructions is not None, "cannot inspect required files in SKILL.md")
    try:
        required = supplements.check_requirements(desired, {})
    except (ValueError, RecursionError):
        raise Stop("cannot verify required supplemental files") from None
    invoked = set(_invocations(instructions))
    # The inventory-based literal check must respect the same sample exclusions.
    instructions = "\n".join(_command_lines(instructions))
    for warning in warnings:
        path = warning["path"]
        check(
            path not in required
            and not _runtime_reference(path, instructions, invoked),
            _REQUIRED_RUNTIME,
        )


def _plan(
    name: str, category: str | None, before: dict, desired: dict
) -> tuple[list[dict], list[dict], dict]:
    """Plan one skill without dispatch. Omitted changes preserve the receiver exactly."""
    from tools import skill_manager_tool as native

    name_ok(name)
    if category is not None:
        name_ok(category)
    # Validate the transition as a whole: even a remove/add pair can alias the
    # same file on a case-insensitive receiver. Never normalize peer paths.
    paths = validate(before | desired).keys() - {"SKILL.md"}
    for path in paths:
        check(
            not any(
                part.strip().casefold() in {"skill.md", ".hermes-catalog.json"}
                for part in path.split("/")
            ),
            "reserved catalog marker or nested skill path; review privately",
        )
    operations = []
    warnings = []
    effective = before.copy()
    check(
        "SKILL.md" in desired and (not before or "SKILL.md" in before),
        "missing required SKILL.md",
    )
    # The descriptor must come first for new skills. No capability check,
    # decoding or warning for a byte-and-mode-identical supporting file.
    for path in ("SKILL.md", *sorted(paths)):
        old, new = before.get(path), desired.get(path)
        if old == new:
            continue
        text, reason = _classify(path, old, new, native)
        if path == "SKILL.md":
            check(
                not reason and text.strip(),
                f"cannot publish SKILL.md: {reason or 'empty descriptor'}",
            )
            op = {
                "action": "patch" if before else "create",
                "name": name,
                "content": text,
            }
            if not before and category is not None:
                op["category"] = category
        elif reason:
            change = (
                "removed" if new is None else "added" if old is None else "modified"
            )
            warnings.append({"path": path, "change": change, "reason": reason})
            continue
        elif new is None:
            op = {"action": "remove_file", "name": name, "file_path": path}
        else:
            op = {
                "action": "write_file",
                "name": name,
                "file_path": path,
                "file_content": text,
            }
        operations.append(op)
        if new is None:
            del effective[path]
        else:
            effective[path] = new

    check_controls(desired, effective)
    if warnings:
        check_skips(warnings, desired)
    return operations, warnings, effective


def project(name, category, before, desired):
    """Filter unrepresentable changes, without treating local edits as writes."""
    _, warnings, effective = _plan(name, category, before, desired)
    return warnings, effective


def build(
    name: str, category: str | None, before: dict, desired: dict
) -> tuple[list[dict], list[dict], dict]:
    """Only the reconciled delta has to fit in a single native batch."""
    from tools import skill_manager_batch

    operations, warnings, effective = _plan(name, category, before, desired)
    # Check only the final candidate, not an intermediate projection. On a
    # first install a required script may never have appeared in any inventory.
    instructions = _text(effective["SKILL.md"][1])
    check(instructions is not None, "cannot inspect required files in SKILL.md")
    for path in _invocations(instructions, local_only=True):
        check(path in effective, _REQUIRED_RUNTIME)
    check(
        len(operations) <= skill_manager_batch._BATCH_MAX_OPS,
        "too many changes for one native skill batch; review separately",
    )
    return operations, warnings, effective
