"""Select a read-only Hermes profile. Never change the receiver's environment."""

import argparse
import json
import os
import re
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import engine as e
from engine import Stop, check


class Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if getattr(namespace, self.dest, None) is not None:
            raise Stop(f"use {option_string} only once")
        if isinstance(values, str) and not values.strip():
            raise Stop(f"{option_string} cannot be blank")
        setattr(namespace, self.dest, values)


def arguments(parser, *, discovery=False):
    if not discovery:
        parser.add_argument("--source", action=Once)
        parser.add_argument(
            "--source-agent",
            action=Once,
            metavar="ID",
            help="Hermes profile ID (or default), here or on --host; reads working files only",
        )
    parser.add_argument("--host", action=Once)
    parser.add_argument("--user", action=Once)
    parser.add_argument("--port", type=int, action=Once)
    parser.add_argument(
        "--hermes-home",
        action=Once,
        help="SSH home (~/.hermes); with named agents, the base above profiles/",
    )


def valid_id(name):
    return isinstance(name, str) and re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,63}", name)


def profile_path(root, name):
    base = Path(root).expanduser().absolute()
    return base if name == "default" else base / "profiles" / name


def live(parent, name, directory):
    # Sender-side metadata only. Never load another agent's config, .env or code.
    try:
        with directory(".deleted", parent) as deleted:
            try:
                os.stat(name, dir_fd=deleted, follow_symlinks=False)
                return False
            except FileNotFoundError:
                pass
    except FileNotFoundError:
        pass
    try:
        with directory(name, parent) as fd:
            for marker in (
                "config.yaml",
                ".env",
                "SOUL.md",
                "profile.yaml",
                "auth.json",
                "state.db",
            ):
                try:
                    if stat.S_ISREG(
                        os.stat(marker, dir_fd=fd, follow_symlinks=False).st_mode
                    ):
                        return True
                except FileNotFoundError:
                    continue
    except (FileNotFoundError, NotADirectoryError):
        pass
    return False


def ids(root, directory):
    found = []
    with directory(profile_path(root, "default")) as base:
        try:
            with directory("profiles", base) as parent, os.scandir(parent) as entries:
                for entry in entries:
                    n = entry.name
                    if (
                        n != "default"
                        and valid_id(n)
                        and entry.is_dir(follow_symlinks=False)
                        and live(parent, n, directory)
                    ):
                        found.append(n)
                        check(len(found) < 4096, "too many profiles")
        except FileNotFoundError:
            pass
    return ["default", *sorted(found)]


def identity(root, name, directory):
    check(valid_id(name), "invalid agent ID")
    path = profile_path(root, name)
    if name != "default":
        with directory(path.parent) as parent:
            check(
                live(parent, name, directory), "missing, deleted or unsafe source agent"
            )
    with directory(path) as profile, directory("skills", profile) as library:
        result = []
        for fd in (profile, library):
            info = os.fstat(fd)
            result.extend(
                [info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", 0)]
            )
        return result


def resolve(opt):
    name = opt.source_agent
    check(
        opt.source is None or not (opt.host or name),
        "use --source or an agent/host, not both",
    )
    check(opt.source or opt.host or name, "select --source, --source-agent or --host")
    if name:
        check(valid_id(name), "use a canonical Hermes profile ID or default")
        check(
            not getattr(opt, "history", False),
            "named agents supply working files; for --history use an explicit path",
        )
        if opt.host:
            opt.agent_root = opt.hermes_home or "~/.hermes"
            opt.hermes_home = opt.agent_root
        else:
            check(
                opt.hermes_home is None and opt.user is None and opt.port is None,
                "SSH options require --host",
            )
            try:
                from hermes_cli import profiles

                opt.agent_root = profiles.resolve_profile_env("default")
                path = profile_path(opt.agent_root, name)
                check(
                    path.is_absolute()
                    and path.resolve() == path
                    and Path(profiles.resolve_profile_env(name)) == path,
                    "linked or ambiguous source agent",
                )
            except (
                ValueError,
                FileNotFoundError,
                ImportError,
                AttributeError,
                RuntimeError,
            ):
                raise Stop(
                    "cannot resolve source agent; check its ID and Hermes profile support"
                ) from None
            opt.source = str(path)
    if opt.hermes_home is None:
        opt.hermes_home = "~/.hermes"


def check_target(home, target, source_home):
    """A receiver's custom root must not redirect writes into another profile."""
    from hermes_constants import profile_layout_root

    base = profile_layout_root(home)

    def under(root):
        # Compare actual directories as well as lexical paths on case-insensitive volumes.
        if target.is_relative_to(root):
            return True
        if not root.exists():
            return False
        return any(p.exists() and p.samefile(root) for p in (target, *target.parents))

    if base != home and target.is_relative_to(home):
        return  # This named receiver's own root, including its custom creation path.
    check(
        not under(base / "profiles") and (home == base or not under(base / "skills")),
        "target belongs to another profile",
    )
    if source_home is not None:
        check(not under(source_home), "target inside source agent")


def local_handoff(opt, home, directory):
    """A prompt for the opposite receiver, never a message or a profile switch."""
    stop = (
        "STOP: verify the two local profiles and the skill's physical location first."
    )
    if any(
        getattr(opt, "return_" + key) is not None
        for key in ("host", "user", "port", "hermes_home")
    ):
        return stop
    try:
        from hermes_cli import profiles
        from hermes_constants import profile_layout_name

        name = profile_layout_name(home) or "default"
        if not (
            valid_id(name)
            and name != opt.source_agent
            and directory.is_relative_to(home / "skills")
            and Path(profiles.resolve_profile_env(name)) == home
        ):
            return stop
    except (OSError, ValueError, RuntimeError, ImportError, AttributeError):
        return stop
    return (
        f"On the receiving agent {opt.source_agent} on this host, use fetch-skill to compare {opt.name} --source-agent {name}. "
        "Verify both profiles and the comparison before requesting a pull."
    )


def discover():
    import file_peer as fp

    parser = argparse.ArgumentParser(
        description="List profile IDs only, here or over SSH", allow_abbrev=False
    )
    arguments(parser, discovery=True)
    opt = parser.parse_args()
    if opt.host:
        opt.hermes_home = opt.hermes_home or "~/.hermes"
        opt.source = opt.name = opt.subdir = opt.from_library = None
        opt.diagnose_enclosing = False
        opt.ref = "HEAD"
        _, root, host = fp._locator(opt)
        ssh = [*e.SSH, *(["-p", str(opt.port)] if opt.port else []), host]
        names = json.loads(fp._remote(ssh, "agents", root))
        check(
            isinstance(names, list)
            and 0 < len(names) <= 4096
            and all(valid_id(n) for n in names)
            and names == ["default", *sorted(set(names) - {"default"})],
            "invalid profile list",
        )
    else:
        check(
            opt.user is None and opt.port is None and opt.hermes_home is None,
            "SSH options require --host",
        )
        from hermes_cli import profiles

        root = profiles.resolve_profile_env("default")
        # list_profile_names() can enumerate the outer installation when a
        # custom HERMES_HOME sits under it. Resolve only entries in our root,
        # through the same native function as an individual named request.
        names = []
        for name in ids(root, fp._directory):
            try:
                if Path(profiles.resolve_profile_env(name)) == profile_path(root, name):
                    names.append(name)
            except (ValueError, FileNotFoundError):
                continue  # Reserved or disappeared during enumeration.
    print(json.dumps({"transport": "ssh" if opt.host else "local", "agents": names}))


if __name__ == "__main__":
    try:
        discover()
    except (
        Stop,
        ValueError,
        TypeError,
        ImportError,
        AttributeError,
        OSError,
        RecursionError,
    ) as exc:
        print(
            json.dumps(
                {
                    "error": str(exc)
                    if isinstance(exc, Stop)
                    else "cannot list agent IDs"
                }
            )
        )
        sys.exit(2)
