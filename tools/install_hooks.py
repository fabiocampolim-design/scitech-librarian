# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Fabio Campolim
"""Install the opt-in publication guard for this repository's linked worktrees."""
import argparse
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from pre_push_guard import GuardError, read_denylist

SOURCE = Path(__file__).resolve().parents[1]


def atomic_write(path, data, mode=0o600):
    fd, name = tempfile.mkstemp(dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        temp.chmod(mode)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def configured_hooks_path(cwd, env):
    result = subprocess.run(["git", "config", "--get", "core.hooksPath"],
                            cwd=cwd, env=env, capture_output=True)
    if result.returncode not in (0, 1):
        raise GuardError("could not verify the hooks configuration")
    return result.returncode == 0


def git_path_line(data):
    # A POSIX pathname may itself end in a newline.
    line = data.removesuffix(b"\n")
    if os.name == "nt":
        line = line.removesuffix(b"\r")
    if not line:
        raise GuardError("could not verify the repository directory")
    return Path(os.fsdecode(line))


def verify_worktree(cwd, env, common):
    # Git searches parent directories if the registered checkout loses its
    # gitfile. A checkout root (including a bare root) has an empty prefix.
    result = subprocess.run(["git", "rev-parse", "--show-prefix", "--git-common-dir"],
                            cwd=cwd, env=env, capture_output=True)
    prefix, _, directory = result.stdout.partition(b"\n")
    if (result.returncode or prefix not in (b"", b"\r") or not directory
            or (cwd / git_path_line(directory)).resolve() != common):
        raise GuardError("could not verify a registered worktree in this repository; "
                         "for manual integration use --prepare-only with an explicit --denylist")


def custom_hooks_path(common):
    # The invoking context can select shared metadata through GIT_COMMON_DIR.
    # GIT_CONFIG alone selects a file only for "git config", not for a push.
    env = os.environ.copy()
    env.pop("GIT_CONFIG", None)
    if configured_hooks_path(None, env):
        return True

    rows = subprocess.check_output(["git", "worktree", "list", "--porcelain", "-z"], env=env)
    for selector in ("GIT_DIR", "GIT_WORK_TREE", "GIT_COMMON_DIR"):
        env.pop(selector, None)
    for row in rows.split(b"\0"):
        if row.startswith(b"worktree "):
            cwd = Path(os.fsdecode(row[len(b"worktree "):]))
            verify_worktree(cwd, env, common)
            if configured_hooks_path(cwd, env):
                return True
    return False


def regular_hook_bytes(hook):
    if hook.is_symlink() or not hook.is_file():
        return b""
    return hook.read_bytes()


def install(denylist, prepare_only):
    directory = subprocess.check_output(["git", "rev-parse", "--git-common-dir"])
    common = git_path_line(directory).resolve()
    runtime = common / "librarian-push-guard"
    hook = common / "hooks" / "pre-push"
    # A virtualenv inside a checkout can disappear when the checkout is removed.
    interpreter = Path(sys._base_executable or sys.executable).resolve()
    if interpreter.is_relative_to(SOURCE):
        raise GuardError("run the installer with a Python installation outside this checkout")
    guard = runtime / "pre_push_guard.py"
    template = (SOURCE / ".githooks/pre-push").read_bytes().replace(b"\r\n", b"\n")
    python_arg = os.fsencode(shlex.quote(interpreter.as_posix()))
    guard_arg = os.fsencode(shlex.quote(guard.as_posix()))
    launcher = template % {b"python": python_arg, b"guard": guard_arg}
    if not prepare_only:
        if custom_hooks_path(common) or (os.path.lexists(hook) and regular_hook_bytes(hook) != launcher):
            raise GuardError("existing hook or custom core.hooksPath preserved. Run with --prepare-only, "
                             "then call its launcher from your pre-push hook with Git's original "
                             "arguments and stdin. Propagate any nonzero exit status.")

    installed_policy = runtime / "denylist.json"
    # A common hook or custom hooks directory can reconnect to a rebuilt
    # runtime. Require the caller's policy without inspecting manual wrappers.
    initialize_empty = (denylist is None and not runtime.exists() and not os.path.lexists(hook)
                        and (not prepare_only or not custom_hooks_path(common)))
    if denylist is not None:
        paths = read_denylist(denylist)
    elif not initialize_empty:
        try:
            read_denylist(installed_policy)
        except GuardError as exc:
            raise GuardError("no valid installed policy; supply an explicit --denylist "
                             "(use a JSON [] for generic-only protection)") from exc

    runtime.mkdir(mode=0o700, exist_ok=True)
    if denylist is not None:
        content = json.dumps(sorted(path.decode("utf-8") for path in paths), indent=2) + "\n"
        atomic_write(installed_policy, content.encode("utf-8"))
    elif initialize_empty:
        # A concurrent explicit configuration takes precedence over the default.
        try:
            fd = os.open(installed_policy, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            read_denylist(installed_policy)
        else:
            with os.fdopen(fd, "wb") as stream:
                stream.write(b"[]\n")

    atomic_write(guard, (SOURCE / "tools/pre_push_guard.py").read_bytes())
    atomic_write(runtime / "publication.ignore", (SOURCE / ".gitignore").read_bytes())
    manual = runtime / "pre-push"
    atomic_write(manual, launcher, 0o700)
    if prepare_only:
        print("Prepared launcher:", manual)
        return
    hook.parent.mkdir(exist_ok=True)
    # Exclusive creation also protects a hook created during installation.
    try:
        with hook.open("xb") as stream:
            stream.write(launcher)
    except FileExistsError:
        if regular_hook_bytes(hook) != launcher:
            raise GuardError("a different hook is present; use --prepare-only for manual integration")
    hook.chmod(0o700)
    print("Installed pre-push guard:", hook)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--denylist", type=Path,
                        help="private UTF-8 JSON array of literal repository-relative paths; "
                             "omitting it preserves an existing list. A first setup with default hooks "
                             "and no existing hook can omit it for generic-only protection")
    parser.add_argument("--prepare-only", action="store_true",
                        help="prepare the stable launcher for manual integration; supply --denylist "
                             "when setting up or restoring a missing policy for a custom hook")
    args = parser.parse_args()
    try:
        install(args.denylist, args.prepare_only)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print("guard installation failed:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
