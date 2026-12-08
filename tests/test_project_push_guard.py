# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Fabio Campolim
"""Publication policy tests use disposable repositories and file-only Git transports."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "install_hooks.py"
PRIVATE = "tests/fixtures/boxed sample.ris"
PUBLIC = "tests/fixtures/shared sample.ris"


class PublicationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="guard's fixture ")
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo = self.tmp / "source repo"
        self.repo.mkdir()
        self.remote = self.tmp / "destination.git"
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(HOME=str(self.home), USERPROFILE=str(self.home),
                        GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0")
        self.git("init", "--quiet", "--template=", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgSign", "false")
        self.git("init", "--bare", "--quiet", "--template=", str(self.remote))
        self.git("remote", "add", "origin", str(self.remote))
        self.put(PUBLIC)
        self.base = self.commit("public sample")
        self.policy = self.tmp / "local policy.json"
        self.policy.write_text(json.dumps([PRIVATE, "restricted directory"]), encoding="utf-8")

    def command(self, args, cwd=None, check=True):
        result = subprocess.run(args, cwd=cwd or self.repo, env=self.env,
                                capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=45)
        if check:
            self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def git(self, *args, **kwargs):
        return self.command(["git", *args], **kwargs)

    def put(self, name, content="shared bibliographic sample\n", cwd=None):
        path = (cwd or self.repo) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")

    def commit(self, message, cwd=None):
        self.git("add", "--force", "--all", cwd=cwd)
        self.git("commit", "--quiet", "-m", message, cwd=cwd)
        return self.git("rev-parse", "HEAD", cwd=cwd).stdout.strip()

    def install(self, *args, tool=TOOL, cwd=None, check=True):
        return self.command([sys.executable, "-I", str(tool), *args], cwd=cwd, check=check)

    def denied_push(self, *refs, cwd=None):
        result = self.git("push", "origin", *refs, cwd=cwd, check=False)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("denied path", result.stderr)

    def test_common_private_names_and_distributable_exceptions(self):
        shutil.copyfile(ROOT / ".gitignore", self.repo / ".gitignore")
        protected = ["backends.json", ".env.local", ".env.bak", "my_queries.json",
                     "queries/field.json", "savedrecs.txt", "export.csv", "sub/export.ris",
                     "reviews/comment.md", "sub/notes.bib", "tests/fixtures/.env.local",
                     "sub/all_records.json", "reports/all_wos.json", ".githubify-rules",
                     "samples/project/JCR_2024.csv", "tests/fixtures/scimagojr2023.csv"]
        allowed = [".env.example", "queries.example.json", PUBLIC,
                   "samples/full/report.pdf", "tests/fixtures/sub/export.csv"]
        for path in protected + allowed:
            with self.subTest(path=path):
                code = self.git("check-ignore", "--no-index", "--", path, check=False).returncode
                self.assertEqual(code, 0 if path in protected else 1)

    def test_ci_runs_read_only_with_immutable_actions_and_lint(self):
        workflow = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
        self.assertRegex(workflow, r"(?m)^permissions:\s*\n  contents: read$")
        actions = re.findall(r"(?m)^\s*- uses: (\S+)", workflow)
        self.assertEqual(sorted(ref.partition("@")[0] for ref in actions),
                         ["actions/checkout", "actions/setup-python"])
        for ref in actions:
            self.assertRegex(ref.partition("@")[2], r"^[0-9a-f]{40}$")
        self.assertRegex(workflow, r"(?m)python -m pip install --quiet pyflakes==3\.4\.0$")

    def test_source_free_linked_worktree_rejects_deleted_ancestor_with_public_blob(self):
        source = self.tmp / "installer checkout"
        linked = self.tmp / "other checkout"
        self.git("worktree", "add", "--quiet", "-b", "installer", str(source))
        self.git("worktree", "add", "--quiet", "-b", "candidate", str(linked))
        # Run the same installer from a checkout that will disappear.
        for name in ["tools/install_hooks.py", "tools/pre_push_guard.py", ".githooks/pre-push",
                     ".gitignore"]:
            self.assertTrue((ROOT / name).is_file(), f"missing installer input {name}")
            dest = source / name
            dest.parent.mkdir(exist_ok=True)
            shutil.copyfile(ROOT / name, dest)
        self.install("--denylist", str(self.policy), cwd=source, tool=source / "tools/install_hooks.py")
        hook = self.repo / ".git/hooks/pre-push"
        self.assertTrue(hook.read_bytes().startswith(b"#!/bin/sh\n"))
        self.assertNotIn(b"\r", hook.read_bytes())
        if os.name != "nt":
            saved = self.repo / ".git/librarian-push-guard/denylist.json"
            self.assertEqual(saved.stat().st_mode & 0o077, 0)
        self.git("worktree", "remove", "--force", str(source))
        self.assertFalse((linked / "tools").exists())
        self.git("push", "origin", "HEAD:refs/heads/safe", cwd=linked)
        self.put(PRIVATE, cwd=linked)
        ancestor = self.commit("reuse public blob at restricted path", linked)
        self.assertEqual(self.git("rev-parse", ancestor + ":" + PRIVATE).stdout,
                         self.git("rev-parse", self.base + ":" + PUBLIC).stdout)
        (linked / PRIVATE).unlink()
        self.commit("remove restricted occurrence", linked)
        self.git("update-ref", "refs/remotes/unrelated/tip", "HEAD", cwd=linked)
        self.denied_push("HEAD:refs/heads/safe", cwd=linked)
        self.denied_push("HEAD:refs/heads/new", cwd=linked)
        self.assertEqual(self.git("ls-remote", "--heads", "origin").stdout.strip(),
                         self.base + "\trefs/heads/safe")

    def test_merge_only_path_is_rejected_and_public_merge_parents_are_allowed(self):
        self.install("--denylist", str(self.policy))
        self.install()  # Refreshing the runtime retains the owner's policy.
        self.git("checkout", "-q", "-b", "side")
        self.put("side.md")
        self.commit("side")
        self.git("checkout", "-q", "main")
        self.put("main.md")
        self.commit("main")
        self.git("push", "origin", "main", "side")
        self.git("merge", "--no-ff", "--no-commit", "side")
        self.put("restricted directory/nested/notes.txt")
        self.commit("merge with restricted path")
        self.denied_push("main")

    def test_replace_ref_cannot_hide_ancestor_of_annotated_tag(self):
        self.install("--denylist", str(self.policy))
        self.put(PRIVATE)
        ancestor = self.commit("restricted path")
        (self.repo / PRIVATE).unlink()
        self.commit("remove occurrence")
        self.git("replace", ancestor, self.base)
        self.git("tag", "-a", "fixture-tag", "-m", "annotated fixture")
        self.denied_push("refs/tags/fixture-tag")
        self.assertEqual(self.git("ls-remote", "--refs", "origin").stdout, "")

    def test_standard_policy_blocks_force_added_export_after_safe_tag_and_delete(self):
        self.install()
        self.git("tag", "-a", "public-tag", "-m", "public")
        self.git("push", "origin", "refs/tags/public-tag")
        self.git("push", "origin", ":refs/tags/public-tag")
        self.put("exports/export.csv")
        self.commit("force add export")
        self.denied_push("HEAD:refs/heads/proposal")

    def test_ref_to_tree_is_refused_when_commit_history_is_unavailable(self):
        self.install()
        self.git("update-ref", "refs/tags/sample-tree", "HEAD^{tree}")
        result = self.git("push", "origin", "refs/tags/sample-tree", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("resolve to commits", result.stderr)
        self.assertEqual(self.git("ls-remote", "--refs", "origin").stdout, "")

    def test_custom_hooks_path_and_existing_hook_survive(self):
        target = self.repo / ".git/hooks/pre-push"
        target.parent.mkdir(exist_ok=True)
        original = b"#!/bin/sh\nexit 13\n"
        target.write_bytes(original)
        self.assertNotEqual(self.install(check=False).returncode, 0)
        self.assertEqual(target.read_bytes(), original)
        target.unlink()
        self.git("config", "core.hooksPath", "team hooks")
        result = self.install(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--prepare-only", result.stderr)
        self.assertEqual(self.git("config", "core.hooksPath").stdout.strip(), "team hooks")
        self.assertFalse(target.exists())
        self.install("--prepare-only", "--denylist", str(self.policy))
        self.assertFalse(target.exists())

    def test_new_custom_hooks_context_requires_explicit_generic_policy(self):
        self.git("config", "core.hooksPath", "external hooks")
        runtime = self.repo / ".git/librarian-push-guard"
        result = self.install("--prepare-only", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--denylist", result.stderr)
        self.assertFalse(runtime.exists())
        self.policy.write_text("[]", encoding="utf-8")
        self.install("--prepare-only", "--denylist", str(self.policy))
        self.assertEqual(json.loads((runtime / "denylist.json").read_text(encoding="utf-8")), [])
        self.assertFalse((self.repo / ".git/hooks/pre-push").exists())
        self.assertFalse((self.repo / "external hooks").exists())

    def test_external_wrapper_runtime_loss_requires_saved_policy(self):
        linked = self.tmp / "manual checkout"
        self.git("worktree", "add", "--quiet", "-b", "manual", str(linked))
        wrapper = self.tmp / "external hooks" / "pre-push"
        wrapper.parent.mkdir()
        contents = b'#!/bin/sh\nexec "$MANUAL_LAUNCHER" "$@"\n'
        wrapper.write_bytes(contents)
        self.git("config", "extensions.worktreeConfig", "true")
        self.git("config", "--worktree", "core.hooksPath", str(wrapper.parent), cwd=linked)
        self.install("--prepare-only", "--denylist", str(self.policy))
        runtime = self.repo / ".git/librarian-push-guard"
        runtime.rename(self.tmp / "saved manual runtime")
        result = self.install("--prepare-only", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--denylist", result.stderr)
        self.assertFalse(runtime.exists())
        self.assertEqual(wrapper.read_bytes(), contents)
        self.install("--prepare-only", "--denylist", str(self.policy))
        self.assertCountEqual(json.loads((runtime / "denylist.json").read_text(encoding="utf-8")),
                              [PRIVATE, "restricted directory"])
        self.assertEqual(wrapper.read_bytes(), contents)
        self.assertEqual(self.git("config", "core.hooksPath", cwd=linked).stdout.strip(),
                         str(wrapper.parent))
        self.assertFalse((self.repo / ".git/hooks/pre-push").exists())

    def test_existing_opaque_common_hook_requires_policy_for_first_preparation(self):
        hook = self.repo / ".git/hooks/pre-push"
        hook.parent.mkdir(exist_ok=True)
        contents = b'#!/bin/sh\nexec "$MANUAL_LAUNCHER" "$@"\n'
        hook.write_bytes(contents)
        result = self.install("--prepare-only", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--denylist", result.stderr)
        self.assertFalse((self.repo / ".git/librarian-push-guard").exists())
        self.assertEqual(hook.read_bytes(), contents)

    def test_direct_hook_from_subdirectory_inspects_paths_from_tree_root(self):
        self.install("--denylist", str(self.policy))
        self.put(PRIVATE)
        revision = self.commit("restricted sample")
        subdir = self.repo / "unrelated"
        subdir.mkdir()
        cmd = [sys.executable, "-I", str(self.repo / ".git/librarian-push-guard/pre_push_guard.py")]
        line = f"HEAD {revision} refs/heads/candidate {'0' * 40}\n"
        result = subprocess.run(cmd, input=line, cwd=subdir, env=self.env,
                                text=True, capture_output=True, timeout=45)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("denied path", result.stderr)

    @unittest.skipIf(os.name == "nt", "colon in a checkout filename is POSIX-only")
    def test_safe_filename_with_pathspec_punctuation_can_be_published(self):
        self.install()
        self.put(":!notes.txt")
        self.commit("punctuation in a public path")
        self.git("push", "origin", "HEAD:refs/heads/public")

    def test_absolute_drive_policy_is_refused(self):
        self.policy.write_text('["C:/outside"]', encoding="utf-8")
        self.assertNotEqual(self.install("--denylist", str(self.policy), check=False).returncode, 0)
        self.assertFalse((self.repo / ".git/hooks/pre-push").exists())

    def test_sibling_worktree_custom_hooks_are_preserved(self):
        linked = self.tmp / "custom checkout"
        self.git("worktree", "add", "--quiet", "-b", "other", str(linked))
        self.git("config", "extensions.worktreeConfig", "true")
        self.git("config", "--worktree", "core.hooksPath", "local tools", cwd=linked)
        for selected_dir in (None, str(self.repo / ".git")):
            with self.subTest(selected_dir=selected_dir):
                if selected_dir:
                    self.env["GIT_DIR"] = selected_dir
                try:
                    result = self.install(check=False)
                finally:
                    self.env.pop("GIT_DIR", None)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--prepare-only", result.stderr)
                self.assertFalse((self.repo / ".git/hooks/pre-push").exists())
                self.assertFalse((self.repo / ".git/librarian-push-guard").exists())
                self.assertEqual(self.git("config", "core.hooksPath", cwd=linked).stdout.strip(),
                                 "local tools")

    def separate_common_directory(self):
        self.git("checkout", "--quiet", "--detach", self.base)
        gitdir = self.repo / ".git"
        common = self.tmp / "shared metadata"
        gitdir.rename(common)
        gitdir.mkdir()
        (common / "HEAD").rename(gitdir / "HEAD")
        self.env.update(GIT_DIR=str(gitdir), GIT_COMMON_DIR=str(common))
        self.assertEqual(self.git("rev-parse", "HEAD").stdout.strip(), self.base)
        return common

    def select_sentinel_hook(self):
        hook = self.tmp / "chosen hooks/pre-push"
        hook.parent.mkdir()
        # Git for Windows also needs the shebang written with LF bytes.
        hook.write_bytes(b"#!/bin/sh\nexit 86\n")
        hook.chmod(0o700)
        self.git("config", "core.hooksPath", hook.parent.as_posix())
        self.assertEqual(Path(self.git("rev-parse", "--git-path", "hooks/pre-push").stdout.strip()),
                         hook)
        self.assertEqual(self.git("hook", "run", "pre-push", check=False).returncode, 86)
        return hook

    def test_selected_common_configuration_refuses_unused_default_hook(self):
        common = self.separate_common_directory()
        hook = self.select_sentinel_hook()
        result = self.install(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--prepare-only", result.stderr)
        self.assertFalse((common / "librarian-push-guard").exists())
        self.assertFalse((common / "hooks/pre-push").exists())
        self.assertEqual(hook.read_bytes(), b"#!/bin/sh\nexit 86\n")

    def test_selected_common_configuration_requires_policy_for_restoration(self):
        common = self.separate_common_directory()
        hook = self.select_sentinel_hook()
        self.install("--prepare-only", "--denylist", str(self.policy))
        runtime = common / "librarian-push-guard"
        runtime.rename(self.tmp / "archived runtime")
        result = self.install("--prepare-only", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--denylist", result.stderr)
        self.assertFalse(runtime.exists())
        self.install("--prepare-only", "--denylist", str(self.policy))
        self.assertCountEqual(json.loads((runtime / "denylist.json").read_text(encoding="utf-8")),
                              [PRIVATE, "restricted directory"])
        self.assertEqual(self.git("hook", "run", "pre-push", check=False).returncode, 86)
        self.assertFalse((common / "hooks/pre-push").exists())
        self.assertEqual(hook.read_bytes(), b"#!/bin/sh\nexit 86\n")

    @unittest.skipIf(os.name == "nt", "a trailing newline in a directory name is POSIX-only")
    def test_preparation_uses_exact_selected_common_directory(self):
        common = self.separate_common_directory()
        actual = self.tmp / "metadata with newline\n"
        common.rename(actual)
        self.env["GIT_COMMON_DIR"] = str(actual)
        different = self.tmp / "metadata with newline"
        different.mkdir()
        self.install("--prepare-only", "--denylist", str(self.policy))
        self.assertTrue((actual / "librarian-push-guard/denylist.json").is_file())
        self.assertFalse((different / "librarian-push-guard").exists())

    def test_unverifiable_listed_checkout_cannot_report_default_hooks(self):
        common = self.separate_common_directory()
        result = self.install(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("verify", result.stderr)
        self.assertFalse((common / "hooks/pre-push").exists())
        self.assertFalse((common / "librarian-push-guard").exists())

    def test_missing_linked_gitfile_cannot_use_parent_checkouts_settings(self):
        linked = self.repo / "nested checkout"
        self.git("worktree", "add", "--quiet", "-b", "nested", str(linked))
        self.git("config", "extensions.worktreeConfig", "true")
        self.git("config", "--worktree", "core.hooksPath", "local hooks", cwd=linked)
        (linked / ".git").rename(self.tmp / "saved gitfile")
        self.assertEqual(Path(self.git("rev-parse", "--show-toplevel", cwd=linked).stdout.strip()),
                         self.repo)
        result = self.install(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("verify", result.stderr)
        self.assertFalse((self.repo / ".git/hooks/pre-push").exists())
        self.assertFalse((self.repo / ".git/librarian-push-guard").exists())

    def test_environment_hooks_configuration_applies_when_selecting_repository(self):
        self.env.update(GIT_DIR=str(self.repo / ".git"), GIT_CONFIG_COUNT="1",
                        GIT_CONFIG_KEY_0="core.hooksPath", GIT_CONFIG_VALUE_0="user hooks")
        result = self.install(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--prepare-only", result.stderr)
        self.assertFalse((self.repo / ".git/librarian-push-guard").exists())
        self.assertFalse((self.repo / ".git/hooks/pre-push").exists())
        del self.env["GIT_CONFIG_COUNT"]
        self.install()
        self.assertTrue((self.repo / ".git/hooks/pre-push").is_file())

    def test_config_only_input_file_cannot_conceal_active_hook_directory(self):
        self.git("config", "core.hooksPath", "repo hooks")
        alternate = self.tmp / "alternate config"
        alternate.write_text("", encoding="utf-8")
        self.env["GIT_CONFIG"] = str(alternate)
        self.assertEqual(self.git("rev-parse", "--git-path", "hooks/pre-push").stdout.strip(),
                         "repo hooks/pre-push")
        result = self.install(check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--prepare-only", result.stderr)
        self.assertFalse((self.repo / ".git/hooks/pre-push").exists())

    def test_surviving_managed_hook_requires_explicit_policy_after_runtime_loss(self):
        self.install("--denylist", str(self.policy))
        hook = self.repo / ".git/hooks/pre-push"
        launcher = hook.read_bytes()
        runtime = self.repo / ".git/librarian-push-guard"
        runtime.rename(self.tmp / "saved runtime")
        for args in ((), ("--prepare-only",)):
            with self.subTest(args=args):
                result = self.install(*args, check=False)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--denylist", result.stderr)
                self.assertEqual(hook.read_bytes(), launcher)
                self.assertFalse(runtime.exists())
        self.install("--denylist", str(self.policy))
        installed = runtime / "denylist.json"
        self.assertCountEqual(json.loads(installed.read_text(encoding="utf-8")),
                              [PRIVATE, "restricted directory"])
        runtime.rename(self.tmp / "restored runtime")
        self.policy.write_text("[]", encoding="utf-8")
        self.install("--denylist", str(self.policy))
        self.assertEqual(json.loads(installed.read_text(encoding="utf-8")), [])
        self.assertEqual(hook.read_bytes(), launcher)
        if os.name != "nt":
            self.assertEqual(installed.stat().st_mode & 0o077, 0)

    def test_old_interpreter_launcher_requires_policy_and_remains_untouched(self):
        self.install("--denylist", str(self.policy))
        hook = self.repo / ".git/hooks/pre-push"
        prior = re.sub(br"(?m)^exec .*? -I ", b"exec '/previous Python' -I ", hook.read_bytes())
        self.assertNotEqual(prior, hook.read_bytes())
        hook.write_bytes(prior)
        runtime = self.repo / ".git/librarian-push-guard"
        runtime.rename(self.tmp / "previous runtime")
        result = self.install("--prepare-only", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--denylist", result.stderr)
        self.assertFalse(runtime.exists())
        result = self.install("--denylist", str(self.policy), check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--prepare-only", result.stderr)
        self.assertEqual(hook.read_bytes(), prior)
        self.install("--prepare-only", "--denylist", str(self.policy))
        self.assertEqual(hook.read_bytes(), prior)
        self.assertCountEqual(json.loads((runtime / "denylist.json").read_text(encoding="utf-8")),
                              [PRIVATE, "restricted directory"])

    def test_manual_launcher_symlink_after_loss_requires_explicit_policy(self):
        self.install("--prepare-only", "--denylist", str(self.policy))
        runtime = self.repo / ".git/librarian-push-guard"
        hook = self.repo / ".git/hooks/pre-push"
        hook.parent.mkdir(exist_ok=True)
        try:
            hook.symlink_to(runtime / "pre-push")
        except OSError:
            self.skipTest("Git hook symlinks are unavailable")
        runtime.rename(self.tmp / "saved manual runtime")
        result = self.install("--prepare-only", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("--denylist", result.stderr)
        self.assertTrue(hook.is_symlink())
        self.assertFalse(runtime.exists())

    def test_invalid_policy_refused_and_lost_installed_policy_blocks_updates(self):
        self.policy.write_text('["../outside"]', encoding="utf-8")
        result = self.install("--denylist", str(self.policy), check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("denylist", result.stderr)
        self.assertFalse((self.repo / ".git/hooks/pre-push").exists())
        self.install()
        installed = self.repo / ".git/librarian-push-guard/denylist.json"
        installed.unlink()
        result = self.git("push", "origin", "HEAD:refs/heads/missing-policy", check=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("denylist", result.stderr)
        self.assertNotEqual(self.install(check=False).returncode, 0)
        self.assertEqual(self.git("ls-remote", "--refs", "origin").stdout, "")


if __name__ == "__main__":
    unittest.main()
