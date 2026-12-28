"""Small, purpose-specific process environments for the trusted receiver."""

import os
import re
from os import getenv


def base():
    # Git changes directory. A relative PATH component could select peer code.
    paths = getenv("PATH", os.defpath).split(os.pathsep)
    path = os.pathsep.join(p for p in paths if os.path.isabs(p))
    env = {"PATH": path or os.defpath}
    if home := getenv("HOME"):
        env["HOME"] = home
    if tmp := getenv("TMPDIR"):
        env["TMPDIR"] = tmp
    return env


def ssh_source(source):
    """SSH URLs or SCP-style hosts, never local paths, file URLs or HTTPS."""
    source = os.fspath(source)
    if "://" in source:
        return source.lower().startswith("ssh://")
    # Match the working-library and Git locators recognized by Peer. A
    # relative local name may itself contain a colon.
    return bool(re.match(r"^(?:[\w.-]+@[\w.-]+:|[\w.-]+:(?:/|~/))", source))


def ssh():
    env = base()
    if sock := getenv("SSH_AUTH_SOCK"):
        env["SSH_AUTH_SOCK"] = sock
    return env


def git(*, use_ssh=False):
    # Keep normal config and include resolution for identity and hooksPath
    # checks, never inherited repo selectors, Git commands, overrides or traces.
    env = ssh() if use_ssh else base()
    if xdg := getenv("XDG_CONFIG_HOME"):
        env["XDG_CONFIG_HOME"] = xdg
    if (config := getenv("GIT_CONFIG_GLOBAL")) is not None:
        env["GIT_CONFIG_GLOBAL"] = config
    if (nosystem := getenv("GIT_CONFIG_NOSYSTEM")) is not None:
        env["GIT_CONFIG_NOSYSTEM"] = nosystem
    return env


def discovery():
    # Select the installed dependencies without requesting any package setup.
    env = base()
    env["HERMES_DISABLE_LAZY_INSTALLS"] = "1"
    if profile := getenv("HERMES_HOME"):
        env["HERMES_HOME"] = profile
    if suffix := getenv("HERMES_DATA_DIR_SUFFIX"):
        env["HERMES_DATA_DIR_SUFFIX"] = suffix
    if state := getenv("HERMES_INSTALL_STATE_DIR"):
        env["HERMES_INSTALL_STATE_DIR"] = state
    return env


def runtime(args, *, compare):
    # Only the receiver needs policy context. Do not silently drop managed or
    # platform-specific restrictions when replacing the launcher process.
    env = discovery()
    if directory := getenv("HERMES_MANAGED_DIR"):
        env["HERMES_MANAGED_DIR"] = directory
    if managed := getenv("HERMES_MANAGED"):
        env["HERMES_MANAGED"] = managed
    if platform := getenv("HERMES_PLATFORM"):
        env["HERMES_PLATFORM"] = platform
    if session := getenv("HERMES_SESSION_PLATFORM"):
        env["HERMES_SESSION_PLATFORM"] = session
    if sid := getenv("HERMES_SESSION_ID"):
        env["HERMES_SESSION_ID"] = sid
    if not compare and (name := getenv("PULL_SKILL_AGENT_NAME")):
        env["PULL_SKILL_AGENT_NAME"] = name
    if not compare and (core := getenv("PULL_SKILL_MODEL_CORE")) is not None:
        env["PULL_SKILL_MODEL_CORE"] = core
    use_ssh = False
    for i, arg in enumerate(args):
        flag, sep, value = arg.partition("=")
        if flag in ("--source", "--host"):
            if not sep and i + 1 < len(args):
                value = args[i + 1]
            use_ssh = bool(value) and (flag == "--host" or ssh_source(value))
    env.update(git(use_ssh=use_ssh))
    return env
