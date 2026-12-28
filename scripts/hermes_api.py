"""The receiver boundary: native Hermes lookup, literal file views and batch edits."""

import json
import os
import uuid
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path

import engine as e


@contextmanager
def _native(failure):
    # Keep local plugin diagnostics and exception text out of the CLI's JSON.
    try:
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            yield
    except e.Stop:
        raise
    except (Exception, SystemExit):  # noqa: BLE001 - untrusted native error payloads
        raise e.Stop(failure) from None


def resolve(name: str, category: str | None = None) -> Path:
    """Return only an unambiguous target for the bare name used by skill_manage."""
    with _native("Cannot establish the native Hermes skill target and protections"):
        return _resolve(name, category)


def check_eligibility(frontmatter):
    """Match the receiver's catalog filters without installing the descriptor."""
    with _native("Cannot verify native Hermes catalog eligibility"):
        from tools import skills_tool as view

        e.check(
            view.skill_matches_platform(frontmatter),
            "Hermes catalog would hide this skill on the receiving platform",
        )
        e.check(
            view.skill_matches_environment(frontmatter, {}),
            "Hermes catalog would hide this skill in the receiving environment",
        )
        e.check(
            view.skill_matches_apps(frontmatter),
            "Hermes catalog would hide this skill; required apps unavailable",
        )


def _check_view(name, expected, roots):
    from tools import skills_tool

    # A flat legacy fallback ignores file_path and may activate dependencies.
    candidates = skills_tool._collect_skill_candidates(
        name, None, [root for _, root in roots]
    )
    e.check(
        candidates == expected, "Ambiguous, aliased or shadowed Hermes skill target"
    )


def _resolve(name, category):
    from agent import skill_utils
    from tools import skill_manager_tool as manager
    from tools import skills_tool as view

    e.check(skill_utils.can_read_skills(), "Hermes skills unavailable in this scope")
    e.check(
        not manager._validate_name(name)
        and name == name.strip()
        and not manager._validate_category(category)
        and (category is None or category == category.strip()),
        "Expected a bare Hermes skill name and optional single category",
    )
    roots, local = view.skill_search_dirs()
    found = manager._find_skill(name)
    directory = found["path"] if found else manager._resolve_skill_dir(name, category)
    md = directory / "SKILL.md"
    # skill_manage first-matches directories; skill_view considers aliases, flat
    # files and project overrides. Refuse even a precedence or identical-copy win.
    e.check(directory.name == name, "Hermes skill name is an alias")
    _check_view(name, [(directory, md)] if found else [], roots)
    e.check(
        directory.resolve() == directory and not skill_utils.is_excluded_skill_path(md),
        "Linked or excluded Hermes skill target",
    )
    owners = [root for _, root in roots if directory.is_relative_to(root)]
    if found:
        e.check(len(owners) == 1, "Conflicting Hermes skill roots")
        root = owners[0]
    else:
        root = skill_utils.get_skill_create_dir() or local
        e.check(
            directory == root / (category or "") / name and owners in ([], [root]),
            "Conflicting Hermes creation roots",
        )
        e.check(
            not directory.exists()
            or (directory.is_dir() and not any(directory.iterdir())),
            "Occupied Hermes creation target",
        )
    # Native root getters resolve links before returning external/create dirs.
    for key in ("create_dir", "external_dirs"):
        for entry in skill_utils._config_str_list(skill_utils._skills_cfg_get(key)):
            path = skill_utils._home_relative(skill_utils._expand_path(entry))
            e.check(
                path.resolve() != root or Path(os.path.abspath(path)) == root,
                "Linked Hermes receiver root",
            )
    e.check(
        not any(
            t == skill_utils.TIER_PROJECT and directory.is_relative_to(r)
            for t, r in roots
        ),
        "Project skill target",
    )
    e.check(
        directory != root
        and not any(
            (p / "SKILL.md").exists()
            for p in directory.parents
            if p.is_relative_to(root)
        ),
        "Nested Hermes skill target",
    )
    names = {name, directory.relative_to(root).as_posix()}
    e.check(
        not names.intersection(skill_utils.get_disabled_skill_names())
        and not view._is_skill_disabled(*names),
        "Hermes skill disabled",
    )
    if found:
        e.check(
            md.is_file() and not md.is_symlink() and md.stat().st_nlink == 1,
            "Linked or missing Hermes descriptor",
        )
        # The view deduplicates symlinks by real path; the native catalog
        # still exposes the shadowed alias and filters unavailable entries.
        rows = [row for row in view._skill_catalog() if row["name"] == name]
        e.check(
            len(rows) == 1
            and rows[0]["path"] == md
            and rows[0]["status"] == "unique"
            and view._declared_skill_name(md) == name,
            "Aliased, mismatched or unavailable Hermes skill",
        )
    _check_ownership(directory, root, local, bool(found))
    return directory


def _check_ownership(directory, root, local, existing):
    from agent.skill_utils import ESSENTIAL_SKILLS
    from hermes_cli.plugins import discover_plugins, get_plugin_manager
    from hermes_cli.skill_catalog import provenance
    from tools import skill_revocation, skill_usage

    name = directory.name
    e.check(not skill_usage.is_locked(name), "Hermes skill locked by owner")
    e.check(
        name not in ESSENTIAL_SKILLS
        and not skill_usage.is_protected_builtin(name)
        and not skill_usage.is_bundled(name),
        "Protected or bundled Hermes skill",
    )
    if root != local:
        # The active profile does not consult a shared library's own sidecars.
        usage = root / ".usage.json"
        if usage.exists() or usage.is_symlink():
            records = json.loads(usage.read_text(encoding="utf-8-sig"))
            e.check(
                not records.get(name, {}).get("locked"),
                "Shared Hermes skill locked by owner",
            )
        manifest = root / ".bundled_manifest"
        if manifest.exists() or manifest.is_symlink():
            lines = manifest.read_text(encoding="utf-8-sig").splitlines()
            e.check(
                all(s.partition(":")[0].strip() != name for s in lines),
                "Bundled Hermes skill",
            )
    provenance.refuse(directory, name=None if existing else name)
    marker = directory / provenance.MARKER
    e.check(
        not marker.exists() and not marker.is_symlink(), "Catalog-owned skill target"
    )
    # The Hub package key need not match the declared name. Check both the
    # profile's native classification and actual install paths, also in shared roots.
    e.check(not skill_usage.is_hub_installed(name), "Hub-owned Hermes skill")
    for base in {root, local}:
        lock = base / ".hub/lock.json"
        if lock.exists() or lock.is_symlink():
            records = json.loads(lock.read_text(encoding="utf-8-sig"))["installed"]
            for key, item in records.items():
                owner = (base / item.get("install_path", key)).resolve()
                e.check(
                    key != name
                    and not directory.is_relative_to(owner)
                    and not owner.is_relative_to(directory),
                    "Hub-owned Hermes skill",
                )
    if existing:
        e.check(
            not skill_revocation.load_refusal(
                directory / "SKILL.md", directory, local.parent
            ),
            "Revoked Hermes skill",
        )
    discover_plugins()
    plugins = get_plugin_manager()
    for item in plugins.list_plugin_skill_metadata():
        qualified = item["name"]
        file = plugins.find_plugin_skill(qualified)
        e.check(
            qualified.rsplit(":", 1)[-1] != name
            and item["frontmatter"].get("name") != name
            and not file.resolve().is_relative_to(directory),
            "Plugin-owned Hermes skill",
        )


def read(name: str, directory: Path, path: str) -> str:
    """File mode even for SKILL.md: no template expansion or dependency setup."""
    failure = "Hermes skill_view could not verify the exact receiver file"
    with _native(failure):
        from tools import skill_manager_tool, skills_tool

        target = directory / e.safe_path(path)
        md = directory / "SKILL.md"
        e.check(
            not skill_manager_tool._validate_name(name)
            and name == directory.name
            and md.is_file()
            and not md.is_symlink()
            and target.is_file()
            and target.resolve() == target
            and target.stat().st_nlink == 1,
            failure,
        )
        roots, _ = skills_tool.skill_search_dirs()
        _check_view(name, [(directory, md)], roots)
        receipt = skills_tool.skill_view(name, file_path=path, preprocess=False)
        data = json.loads(receipt, object_pairs_hook=_unique)
        # Native file views strip a UTF-8 BOM and use universal newlines.
        # Decode strictly: a replacement character must not hide bad bytes.
        e.check(
            receipt.source == (directory, target, None)
            and data["success"] is True
            and data["name"] == name
            and data["file"] == path
            and not data.get("is_binary")
            and "\x00" not in data["content"]
            and data["content"] == target.read_text(encoding="utf-8-sig"),
            failure,
        )
        return data["content"]


def _unique(pairs):
    # json.loads otherwise silently drops an earlier conflicting success flag.
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError
    return data


def _applied(result, operations):
    # Check ordered identities, not a generic success flag or count: plugins
    # may transform the receipt, including after an edit has already landed.
    rows = result["results"]
    if (
        result["success"] is not True
        or result.keys() - {"success", "operations_applied", "results", "skill_git"}
        or type(result["operations_applied"]) is not int
        or not isinstance(rows, list)
        or not result["operations_applied"] == len(operations) == len(rows)
    ):
        return False
    for row, op in zip(rows, operations, strict=True):
        if row["success"] is not True:
            return False
        fields = {
            k: v for k, v in row.items() if k not in ("lint_warnings", "lint_hint")
        }
        if fields != {
            "success": True,
            "name": op["name"],
            "action": op["action"],
            "file_path": op.get("file_path"),
        }:
            return False
    return True


def dispatch(operations: list[dict]) -> dict:
    """One real batch. Never retry or fall back to a direct skill or file write."""
    failure = "Hermes skill_manage refused or could not confirm the batch; inspect the receiver, do not replay"
    with _native(failure):
        from approval import write_approval
        from hermes_cli.plugins import discover_plugins
        from tools import calls, skill_manager_tool

        discover_plugins()
        entry = calls.registry.get_entry("skill_manage")
        if not operations or entry.handler.__module__ != skill_manager_tool.__name__:
            raise ValueError
        receipt = calls.handle_function_call(
            "skill_manage",
            {"operations": deepcopy(operations)},
            session_id=os.getenv("HERMES_SESSION_ID") or None,
            tool_call_id=uuid.uuid4().hex,
        )
        result = json.loads(receipt, object_pairs_hook=_unique)
        if result.get("staged") is True:
            # Hermes staging is best effort. Never advertise an approval that
            # wasn't saved, was replaced, or points to another batch.
            pending_id = result["pending_id"]
            record = write_approval.get_pending(write_approval.SKILLS, pending_id)
            if (
                result["success"] is True
                and not (
                    result.keys()
                    - {"success", "staged", "pending_id", "gist", "message"}
                )
                and record
                and record["subsystem"] == write_approval.SKILLS
                and record["payload"] == {"action": "batch", "operations": operations}
            ):
                return {"status": "PENDING", "pending_id": pending_id}
        elif _applied(result, operations):
            return {"status": "APPLIED"}
    raise e.Stop(failure)


def check_workspace(path):
    """Private snapshots and drafts must not be discoverable through custom roots."""
    with _native("Cannot verify workspace isolation"):
        from agent import skill_utils
        from tools import skills_tool

        e.check(
            skill_utils.can_read_skills(), "Hermes skills unavailable in this scope"
        )
        roots, local = skills_tool.skill_search_dirs()
        destinations = {root for _, root in roots} | {local}
        for key in ("create_dir", "external_dirs"):
            for entry in skill_utils._config_str_list(skill_utils._skills_cfg_get(key)):
                destinations.add(
                    skill_utils._home_relative(
                        skill_utils._expand_path(entry)
                    ).resolve()
                )
        e.check(
            path.resolve() == path
            and all(
                not path.is_relative_to(root) and not root.is_relative_to(path)
                for root in destinations
            ),
            "private workspace overlaps a Hermes skill root or link",
        )
