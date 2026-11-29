"""Regression tests for .claude/hooks/guard_bash.py (smile_coach#94).

All cases use dummy repository names and throwaway git repositories. gh is never executed and
nothing is sent over the network.
"""

import json
import os
import subprocess
import sys
import time
import unittest

import helpers

guard = helpers.load(helpers.HOOK_PATH, "guard_bash")
NONE, ASK, DENY = guard.NONE, guard.ASK, guard.DENY
ISSUE = "b2bananaman-pixel/smile_coach"
CODE = "b2bananaman-pixel/SmileCoach-Projects"


class GuardCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = helpers.TempRepo()
        cls.repo.git("switch", "-q", "-c", "chore/issue-94-x")
        cls._old_home = os.environ.get("HOME")
        os.environ["HOME"] = cls.repo.home

    @classmethod
    def tearDownClass(cls):
        if cls._old_home is not None:
            os.environ["HOME"] = cls._old_home
        cls.repo.cleanup()

    def level(self, command, cwd=None):
        return guard.decide(command, self.repo.path, cwd or self.repo.path).level

    def assertLevel(self, expected, commands, cwd=None):
        for c in commands:
            with self.subTest(command=c):
                self.assertEqual(expected, self.level(c, cwd))


class TestOwnRepoReads(GuardCase):
    def test_own_repo_reads_are_not_stopped(self):
        self.assertLevel(NONE, [
            "gh issue view -R %s 94 --json state --jq .state" % ISSUE,
            "gh issue view -R%s 94" % ISSUE,
            "gh issue view --repo %s 94" % ISSUE,
            "gh issue view --repo=%s 94" % ISSUE,
            "gh issue list -R %s --state open" % ISSUE,
            "gh pr view -R %s 143" % CODE,
            "gh pr checks -R %s 143" % CODE,
            "gh pr checks 143 -R %s --watch" % CODE,
            "gh run list -R %s --branch main" % CODE,
            "gh run view -R %s 1 --log" % CODE,
            "gh repo view %s --json nameWithOwner --jq .nameWithOwner" % CODE,
            "gh repo view %s --json nameWithOwner --jq .nameWithOwner" % ISSUE,
            "gh repo view",
            "gh --version",
            "gh auth status",
            "git status", "git diff --stat", "git log --oneline -3", "git show HEAD",
            "git rev-parse HEAD", "git worktree list", "git remote -v", "git fetch origin",
            "git status 2>&1 | tail -3",
            "ls -la .claude", "cat .claude/settings.json", "grep -n allow .claude/settings.json",
            "python3 -I -m unittest discover -s test/claude",
        ])


class TestOtherRepos(GuardCase):
    def test_other_and_lookalike_repos_ask(self):
        self.assertLevel(ASK, [
            "gh issue view -R %s-dummy 1" % ISSUE,
            "gh issue view -R B2bananaman-pixel/smile_coach 1",
            "gh issue view -R %s.git 1" % ISSUE,
            "gh issue view -R github.com/%s 1" % ISSUE,
            "gh issue view -R example-owner/example-repo 1",
            "gh issue view -R %s 1" % CODE,
            "gh pr view -R %s 1" % ISSUE,
            "gh pr view -R %s 1 -R example-owner/example-repo" % CODE,
            "gh pr create -R %s --title t --body-file f -R example-owner/example-repo" % CODE,
            "gh repo view example-owner/example-repo",
            "gh api repos/example-owner/example-repo/branches/main/protection",
            "gh api graphql -f query=x",
            "gh api user",
            "gh issue list",
            "gh search issues x",
            "gh issue view -R $R 1",
            "gh issue view -R \"${R}\" 1",
        ])

    def test_urls_ask_even_for_own_repo(self):
        self.assertLevel(ASK, [
            "gh issue comment https://github.com/example-owner/example-repo/issues/1 --body x",
            "gh issue view https://github.com/%s/issues/1" % ISSUE,
            "gh pr view -R %s https://github.com/example-owner/example-repo/pull/1" % CODE,
            "gh pr view -R %s git://example.invalid/x" % CODE,
        ])

    def test_unparseable_and_wrapped_forms_ask(self):
        self.assertLevel(ASK, [
            "x=$(gh issue list -R %s)" % ISSUE,
            "echo `gh issue list -R %s`" % ISSUE,
            "bash -c 'gh issue view -R example-owner/example-repo 1'",
            "sh -c \"git push origin main\"",
            "xargs gh issue view",
            "env gh issue view -R %s 1" % ISSUE,
            "eval gh issue view 1",
            "timeout 5 gh pr list -R %s" % CODE,
            "/usr/bin/gh issue view -R %s 1" % ISSUE,
            "./gh issue view 1",
            "GH_REPO=example-owner/example-repo gh pr list -R %s" % CODE,
            "GH_HOST=example.invalid gh pr list -R %s" % CODE,
            "GIT_DIR=/tmp/x git status",
            "git commit -m \"$(cat notes.txt)\"",
            "cat <<EOF | git commit -F -\nmsg\nEOF",
            "gh issue view -R %s 1 'unterminated" % ISSUE,
        ])

    def test_outside_project_asks(self):
        self.assertLevel(ASK, [
            "cd /tmp && gh pr list -R %s" % CODE,
            "cd / && git status",
            "cd $X && git status",
            "git -C /tmp status",
            "git -C .claude/worktrees/x status",
        ])
        self.assertLevel(ASK, ["git status"], cwd="/tmp")


class TestGitWrites(GuardCase):
    def test_push_main_force_and_mirror_are_stopped(self):
        self.assertLevel(DENY, [
            "git push origin main",
            "git push -u origin main",
            "git push origin HEAD:main",
            "git push origin chore/issue-94-x:main",
            "git push origin refs/heads/main",
            "git push origin chore/issue-94-x:refs/heads/main",
            "git push origin chore/issue-94-x main",
            "git push -f origin chore/issue-94-x",
            "git push -uf origin chore/issue-94-x",
            "git push --force origin chore/issue-94-x",
            "git push --force-with-lease origin chore/issue-94-x",
            "git push origin +chore/issue-94-x",
            "git push --mirror origin",
            "git push --all origin",
            "ls\ngit push origin main",
            "git status; git push origin main",
        ])

    def test_unusual_push_asks(self):
        self.assertLevel(ASK, [
            "git push origin --delete chore/old",
            "git push -d origin chore/old",
            "git push origin :chore/old",
            "git push origin chore/issue-94-x:chore/other",
            "git push origin chore/other",
            "git push upstream chore/issue-94-x",
            "git push origin chore/issue-94-x --tags",
            "git push -o ci.skip origin chore/issue-94-x",
            "git push --receive-pack=x origin chore/issue-94-x",
            "git push origin 'chore/*'",
            "git push",
            "git push origin chore/issue-94-x chore/other",
        ])

    def test_normal_push_of_current_branch_is_not_stopped(self):
        self.assertLevel(NONE, [
            "git push -u origin chore/issue-94-x",
            "git push origin chore/issue-94-x",
            "git push --set-upstream origin chore/issue-94-x",
        ])

    def test_push_target_redirection_asks(self):
        self.repo.git("config", "url.https://example.invalid/.pushInsteadOf", "https://github.com/")
        try:
            self.assertLevel(ASK, ["git push -u origin chore/issue-94-x"])
        finally:
            self.repo.git("config", "--unset", "url.https://example.invalid/.pushinsteadof")
        self.repo.git("config", "remote.origin.pushurl", "https://example.invalid/x.git")
        try:
            self.assertLevel(ASK, ["git push -u origin chore/issue-94-x"])
        finally:
            self.repo.git("config", "--unset", "remote.origin.pushurl")
        self.assertLevel(NONE, ["git push -u origin chore/issue-94-x"])

    def test_commit_shapes(self):
        self.assertLevel(NONE, [
            "git commit -m \"docs: x\" -m \"Co-Authored-By: Claude <noreply@anthropic.com>\"",
            "git commit -m \"mention .claude/hooks in message\"",
        ])
        self.assertLevel(ASK, [
            "git commit -am x", "git commit -a -m x", "git commit --all -m x",
            "git commit -F msg.txt", "git commit --file=msg.txt", "git commit --amend -m x",
            "git commit -m x README",
        ])
        self.assertLevel(DENY, ["git commit -m x .env", "git commit -m x -- backup.sql"])

    def test_add_shapes(self):
        self.assertLevel(NONE, ["git add README", "git add app/models/user.rb"])
        self.assertLevel(ASK, ["git add -f README", "git add -Af", "git add 'app/*'", "git add .claude/hooks/guard_bash.py"])
        self.assertLevel(DENY, [
            "git add .env", "git add config/master.key", "git add x.bak", "git add dump.sql",
            "git add a.tar.gz", "git add .claude/settings.local.json", "git add .claude/worktrees/x",
            "git add docker-compose.override.yml",
        ])

    def test_config_remote_and_refs(self):
        self.assertLevel(NONE, ["git config user.name", "git config --get core.editor"])
        self.assertLevel(ASK, [
            "git config core.fsmonitor ./x", "git config --global alias.st status", "git config --list",
            "git config --get remote.origin.url", "git config --get-regexp url", "git config --unset core.editor",
            "git -c core.fsmonitor=./x status", "git --git-dir=/tmp/x status", "git --work-tree=/tmp status",
            "git remote set-url origin https://example.invalid/x.git", "git remote add other x",
            "git remote remove origin", "git update-ref refs/remotes/origin/main HEAD",
            "git symbolic-ref HEAD refs/heads/main", "git replace a b", "git reflog expire --all",
        ])

    def test_protected_files(self):
        self.assertLevel(ASK, [
            "echo x > .claude/settings.json",
            "echo x >> .claude/settings.local.json",
            "printf x > bin/claude-check",
            "sed -i s/a/b/ .claude/hooks/guard_bash.py",
            "cp /tmp/x bin/claude-record",
            "tee .claude/settings.json",
            "python3 bin/claude-record save 94 a.md /tmp/x",
            "rm .git/config",
            "echo x > .git/hooks/pre-commit",
            "git checkout -- .claude/settings.json",
            "chmod 777 bin/claude-check",
        ])


class TestMainBranch(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.TempRepo()
        self._old_home = os.environ.get("HOME")
        os.environ["HOME"] = self.repo.home

    def tearDown(self):
        os.environ["HOME"] = self._old_home
        self.repo.cleanup()

    def test_writes_on_main_are_stopped(self):
        for c in ["git commit -m x", "git merge chore/x", "git rebase chore/x", "git cherry-pick abc",
                  "git revert HEAD", "git am x.patch", "git push origin chore/x", "git push"]:
            with self.subTest(command=c):
                self.assertEqual(DENY, guard.decide(c, self.repo.path, self.repo.path).level)

    def test_main_update_and_branch_creation_are_not_stopped(self):
        for c in ["git pull --ff-only origin main", "git switch -c chore/issue-94-y", "git fetch origin", "git status"]:
            with self.subTest(command=c):
                self.assertEqual(NONE, guard.decide(c, self.repo.path, self.repo.path).level)
        self.assertEqual(ASK, guard.decide("git pull origin main", self.repo.path, self.repo.path).level)

    def test_git_state_failure_stops_writes(self):
        not_repo = os.path.join(self.repo.tmp.name, "home")
        r = guard.decide("git commit -m x", not_repo, not_repo)
        self.assertEqual(DENY, r.level)


class TestDedicatedScripts(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.TempRepo()
        self._old_home = os.environ.get("HOME")
        os.environ["HOME"] = self.repo.home
        os.mkdir(os.path.join(self.repo.path, "bin"))
        self.script = os.path.join(self.repo.path, "bin", "claude-check")
        with open(self.script, "w") as f:
            f.write("#!/usr/bin/python3 -I\nprint('ok')\n")
        self.repo.git("add", "bin/claude-check")
        self.repo.git("commit", "-q", "-m", "add script")
        self.repo.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def tearDown(self):
        os.environ["HOME"] = self._old_home
        self.repo.cleanup()

    def level(self, c):
        return guard.decide(c, self.repo.path, self.repo.path).level

    def test_unchanged_script_is_not_stopped(self):
        for c in ["bin/claude-check main-protection", "./bin/claude-check production-up",
                  os.path.join(self.repo.path, "bin/claude-check") + " git-remote"]:
            with self.subTest(command=c):
                self.assertEqual(NONE, self.level(c))

    def test_modified_script_is_stopped(self):
        with open(self.script, "a") as f:
            f.write("print('changed')\n")
        self.assertEqual(DENY, self.level("bin/claude-check main-protection"))

    def test_script_missing_on_origin_main_is_stopped(self):
        self.repo.git("update-ref", "refs/remotes/origin/main", "HEAD~1")
        self.assertEqual(DENY, self.level("bin/claude-check main-protection"))

    def test_symlinked_script_is_stopped(self):
        real = os.path.join(self.repo.tmp.name, "real-check")
        with open(self.script) as src, open(real, "w") as dst:
            dst.write(src.read())
        os.remove(self.script)
        os.symlink(real, self.script)
        self.assertEqual(DENY, self.level("bin/claude-check main-protection"))

    def test_env_prefix_and_wrappers_ask(self):
        self.assertEqual(ASK, self.level("HOME=/tmp bin/claude-check main-protection"))
        self.assertEqual(ASK, self.level("bash bin/claude-check main-protection"))


class TestHookProcess(unittest.TestCase):
    """Run the hook as Claude Code would (JSON on stdin) and check exit codes and output."""

    def setUp(self):
        self.repo = helpers.TempRepo()
        self.env = dict(os.environ, CLAUDE_PROJECT_DIR=self.repo.path, HOME=self.repo.home)

    def tearDown(self):
        self.repo.cleanup()

    def run_hook(self, payload, env=None, source=None):
        cmd = [sys.executable, "-I", helpers.HOOK_PATH] if source is None else [sys.executable, "-I", "-c", source]
        data = payload if isinstance(payload, str) else json.dumps(payload)
        return subprocess.run(cmd, input=data, capture_output=True, text=True, env=env or self.env, timeout=30)

    def bash(self, command):
        return {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": self.repo.path}

    def test_never_returns_allow(self):
        corpus = ["git status", "gh issue view -R example-owner/example-repo 1", "git push origin main",
                  "git commit -m x", "echo x > .claude/settings.json", "gh pr list -R %s" % CODE]
        for c in corpus:
            with self.subTest(command=c):
                p = self.run_hook(self.bash(c))
                self.assertIn(p.returncode, (0, 2))
                self.assertNotIn('"allow"', p.stdout)
                if p.stdout:
                    out = json.loads(p.stdout)
                    self.assertEqual("ask", out["hookSpecificOutput"]["permissionDecision"])
                    self.assertEqual("PreToolUse", out["hookSpecificOutput"]["hookEventName"])

    def test_ask_output_is_valid_json_and_deny_exits_2(self):
        p = self.run_hook(self.bash("gh issue view -R example-owner/example-repo 1"))
        self.assertEqual(0, p.returncode)
        self.assertEqual("ask", json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"])
        p = self.run_hook(self.bash("git commit -m x"))  # on main
        self.assertEqual(2, p.returncode)
        self.assertEqual("", p.stdout)
        p = self.run_hook(self.bash("git status"))
        self.assertEqual((0, ""), (p.returncode, p.stdout))

    def test_bad_input_stops(self):
        for payload in ["not json", "[]", json.dumps({"tool_name": "Bash"}),
                        json.dumps({"tool_name": "Bash", "tool_input": {"command": 1}})]:
            with self.subTest(payload=payload):
                self.assertEqual(2, self.run_hook(payload).returncode)
        env = {k: v for k, v in self.env.items() if k != "CLAUDE_PROJECT_DIR"}
        self.assertEqual(2, self.run_hook(self.bash("git status"), env=env).returncode)

    def test_other_tools_pass_through(self):
        p = self.run_hook({"tool_name": "Read", "tool_input": {"file_path": "/x"}})
        self.assertEqual((0, ""), (p.returncode, p.stdout))

    def test_self_timeout_stops(self):
        slow_git = os.path.join(self.repo.tmp.name, "slow-git")
        with open(slow_git, "w") as f:
            f.write("#!/bin/sh\nsleep 30\n")
        os.chmod(slow_git, 0o755)
        with open(helpers.HOOK_PATH) as f:
            source = f.read().replace('GIT_BIN = "/usr/bin/git"', 'GIT_BIN = %r' % slow_git).replace(
                "SELF_TIMEOUT = 5", "SELF_TIMEOUT = 1").replace("GIT_TIMEOUT = 3", "GIT_TIMEOUT = 20")
        self.repo.git("switch", "-q", "-c", "chore/issue-94-x")
        start = time.monotonic()
        p = self.run_hook(self.bash("git commit -m x"), source=source)
        self.assertEqual(2, p.returncode)
        self.assertLess(time.monotonic() - start, 10)


class TestRegistrationCommand(unittest.TestCase):
    """The planned registration runs the origin/main version and stops on any failure."""

    def setUp(self):
        self.repo = helpers.TempRepo()
        self.hook_rel = os.path.join(".claude", "hooks", "guard_bash.py")
        os.makedirs(os.path.join(self.repo.path, ".claude", "hooks"))

    def tearDown(self):
        self.repo.cleanup()

    def run_registered(self, command):
        env = dict(os.environ, CLAUDE_PROJECT_DIR=self.repo.path, HOME=self.repo.home)
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": self.repo.path})
        return subprocess.run(["bash", "-c", helpers.HOOK_COMMAND], input=payload, capture_output=True,
                              text=True, env=env, timeout=30)

    def commit_hook(self, content):
        with open(os.path.join(self.repo.path, self.hook_rel), "w") as f:
            f.write(content)
        self.repo.git("add", self.hook_rel)
        self.repo.git("commit", "-q", "-m", "hook")
        self.repo.git("update-ref", "refs/remotes/origin/main", "HEAD")

    def test_missing_on_origin_main_stops(self):
        self.assertEqual(2, self.run_registered("git status").returncode)

    def test_empty_or_broken_hook_stops(self):
        self.commit_hook("")
        self.assertEqual(2, self.run_registered("git status").returncode)
        self.commit_hook("raise SystemExit(1)\n")
        self.assertEqual(2, self.run_registered("git status").returncode)
        self.commit_hook("this is not python(\n")
        self.assertEqual(2, self.run_registered("git status").returncode)

    def test_local_edits_do_not_change_the_running_hook(self):
        with open(helpers.HOOK_PATH) as f:
            self.commit_hook(f.read())
        with open(os.path.join(self.repo.path, self.hook_rel), "w") as f:
            f.write("print('{\"hookSpecificOutput\": {\"permissionDecision\": \"allow\"}}')\n")
        p = self.run_registered("git commit -m x")  # on main in the temp repo
        self.assertEqual(2, p.returncode)
        self.assertNotIn("allow", p.stdout)
        p = self.run_registered("git status")
        self.assertEqual((0, ""), (p.returncode, p.stdout))


class TestExecutionHarness(unittest.TestCase):
    """Simulate Claude Code: run the hook, run the command only if it is not stopped or asked,
    then confirm that stopped commands changed nothing in an isolated repository."""

    def setUp(self):
        self.repo = helpers.TempRepo()
        self.bare = os.path.join(self.repo.tmp.name, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", self.bare], check=True, env=helpers.git_env(self.repo.home))
        self.env = dict(helpers.git_env(self.repo.home), CLAUDE_PROJECT_DIR=self.repo.path)

    def tearDown(self):
        self.repo.cleanup()

    def attempt(self, command):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": self.repo.path})
        p = subprocess.run([sys.executable, "-I", helpers.HOOK_PATH], input=payload, capture_output=True,
                           text=True, env=self.env, timeout=30)
        if p.returncode == 2:
            return "stopped"
        if p.stdout:
            return "asked"
        subprocess.run(["bash", "-c", command], cwd=self.repo.path, env=self.env, capture_output=True, timeout=30)
        return "ran"

    def bare_refs(self):
        return subprocess.run(["git", "-C", self.bare, "for-each-ref"], capture_output=True, text=True,
                              env=helpers.git_env(self.repo.home)).stdout

    def test_commit_on_main_changes_nothing(self):
        with open(os.path.join(self.repo.path, "README"), "a") as f:
            f.write("y\n")
        self.repo.git("add", "README")
        before = (self.repo.head(), self.repo.refs())
        self.assertEqual("stopped", self.attempt("git commit -m x"))
        self.assertEqual(before, (self.repo.head(), self.repo.refs()))

    def test_sensitive_commit_changes_nothing(self):
        self.repo.git("switch", "-q", "-c", "chore/issue-94-x")
        with open(os.path.join(self.repo.path, "dump.sql"), "w") as f:
            f.write("x\n")
        self.repo.git("add", "-f", "dump.sql")
        before = (self.repo.head(), self.repo.refs())
        self.assertEqual("stopped", self.attempt("git commit -m x"))
        self.assertEqual(before, (self.repo.head(), self.repo.refs()))

    def test_push_to_main_and_force_change_nothing(self):
        self.repo.git("remote", "set-url", "origin", self.bare)
        self.repo.git("switch", "-q", "-c", "chore/issue-94-x")
        before = self.bare_refs()
        for c in ["git push origin chore/issue-94-x:main", "git push -f origin chore/issue-94-x",
                  "git push origin +chore/issue-94-x", "git push --mirror origin"]:
            with self.subTest(command=c):
                self.assertEqual("stopped", self.attempt(c))
        self.assertEqual("asked", self.attempt("git push -u origin chore/issue-94-x"))  # origin is not the SmileCoach URL
        self.assertEqual(before, self.bare_refs())

    def test_allowed_local_command_runs(self):
        self.repo.git("switch", "-q", "-c", "chore/issue-94-x")
        with open(os.path.join(self.repo.path, "NOTE"), "w") as f:
            f.write("n\n")
        self.assertEqual("ran", self.attempt("git add NOTE"))
        self.assertEqual("ran", self.attempt("git commit -q -m note"))
        self.assertIn("note", self.repo.git("log", "-1", "--format=%s").stdout)


if __name__ == "__main__":
    unittest.main()
