# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Fabio Campolim
"""Check the actual trees reachable from Git's pre-push updates (stdin)."""
import argparse
import json
import os
from pathlib import Path, PureWindowsPath
import re
import subprocess
import sys
import tempfile


class GuardError(ValueError):
    pass


def read_denylist(file):
    """Read literal UTF-8 Git paths. A tree entry also protects its descendants."""
    try:
        entries = json.loads(file.read_text(encoding="utf-8"))
        if not isinstance(entries, list):
            raise ValueError
        paths = set()
        for entry in entries:
            if not isinstance(entry, str) or "\x00" in entry or "\\" in entry:
                raise ValueError
            path = entry.removesuffix("/")
            if PureWindowsPath(path).drive or any(part in ("", ".", "..") for part in path.split("/")):
                raise ValueError
            paths.add(path.encode("utf-8"))
        return paths
    except (OSError, ValueError) as exc:
        raise GuardError("missing or invalid denylist (expected a JSON array of repository-relative paths)") from exc


def git(*args, data=None, cwd=None, env=None, codes=(0,),
        failure="Git could not inspect the complete push history or its path policy"):
    result = subprocess.run(["git", "--no-replace-objects", *args], input=data,
                            cwd=cwd, env=env, capture_output=True)
    if result.returncode not in codes:
        # Diagnostics from Git can contain private names. Keep them local.
        raise GuardError(failure)
    return result.stdout


def tips_from_updates(lines):
    tips = set()
    for line in lines:
        fields = line.split()
        if len(fields) != 4:
            raise GuardError("invalid pre-push input (expected four fields per update)")
        local, remote = fields[1], fields[3]
        if (not re.fullmatch(b"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64})", local)
                or len(remote) != len(local) or not re.fullmatch(b"[0-9a-fA-F]+", remote)):
            raise GuardError("invalid object ID in pre-push input")
        if local.strip(b"0"):
            tips.add(local)
    return tips


def reachable_paths(tips, denied):
    # Walk the complete local tips. A different remote's tracking refs say
    # nothing about which ancestry this destination already has.
    env = dict(os.environ, GIT_GRAFT_FILE=os.devnull, GIT_NO_LAZY_FETCH="1",
               GIT_ALLOW_PROTOCOL="")
    if git("rev-parse", "--is-shallow-repository", env=env).strip() != b"false":
        raise GuardError("complete history is required; inspect from a full clone")
    revisions = b"".join(oid + b"^{commit}\n" for oid in tips)
    trees = git("rev-list", "--no-commit-header", "--format=%T", "--stdin",
                data=revisions, env=env,
                failure="incoming refs must resolve to commits with complete readable history")
    names = set()
    for tree in set(trees.splitlines()):
        listing = git("ls-tree", "--full-tree", "-r", "-t", "-z", tree.decode("ascii"), env=env)
        for record in listing.split(b"\0"):
            if record:
                metadata, path = record.split(b"\t", 1)
                if path in denied:
                    raise GuardError("denied path in reachable history (local denylist)")
                # A trailing slash lets Git match directory-only ignore rules.
                names.add(path + b"/" if metadata.startswith(b"040000 ") else path)
    return names


def check_standard_paths(names, policy):
    # Evaluate the installed .gitignore with Git itself. Its worktree is
    # empty so historical/per-worktree overrides cannot weaken the policy.
    with tempfile.TemporaryDirectory(prefix="librarian-paths-") as temp:
        work = Path(temp)
        (work / ".gitignore").write_bytes(policy.read_bytes())
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        git("init", "--quiet", "--template=", cwd=work, env=env)
        matches = git("-c", "core.excludesFile=" + os.devnull, "-c", "core.ignoreCase=false",
                      "check-ignore", "--no-index", "-z", "--stdin", cwd=work, env=env,
                      data=b"".join(b"./" + name + b"\0" for name in names), codes=(0, 1))
        if matches:
            raise GuardError("denied path in reachable history (standard path policy)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("remote", nargs="?", help="remote name supplied by Git")
    parser.add_argument("location", nargs="?", help="remote location supplied by Git")
    parser.parse_args()
    runtime = Path(__file__).resolve().parent
    try:
        tips = tips_from_updates(sys.stdin.buffer)
        if tips:
            denied = read_denylist(runtime / "denylist.json")
            names = reachable_paths(tips, denied)
            check_standard_paths(names, runtime / "publication.ignore")
    except (OSError, ValueError) as exc:
        print("pre-push guard blocked publication:", exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
