"""Invariants of .claude/settings.json (smile_coach#94, PR 2: hook registration and rule additions).

The static rule check below re-implements a simple glob match (``*`` = any characters, whole-string match,
deny > ask > allow) for representative single commands. It does NOT reproduce or guarantee Claude Code's own
matcher (compound commands, wrappers, the trailing `` *`` word boundary, etc.). The 142-case script used in
smile_coach#92 was not kept, so these cases are a partial reconstruction, not a re-run of all 142 cases.
"""

import hashlib
import json
import os
import re
import unittest

import helpers

SETTINGS = os.path.join(helpers.ROOT, ".claude", "settings.json")

# SHA-256 of json.dumps(list, ensure_ascii=False) for the lists as they were before PR 2 (allow 53, ask 80, deny 109).
ORIGINAL = {
    "allow": (53, "567195d8de5b71c10aa3ca0ba19d590c67e2838e5a4a1440d45b50e22b002805"),
    "ask": (80, "6d4e7191b436fba2b3355252310244a6310520c017ab0d1ef5c7da8359b977aa"),
    "deny": (109, "2384d0d3a18292310a32e3e3d06181908e74f739588257d2110eda8c2d9d0df0"),
}

ADDED_ALLOW = [
    "Bash(python3 -I -B -m unittest discover -s test/claude)",
    "Bash(bin/claude-check main-protection)",
    "Bash(bin/claude-check production-up)",
    "Bash(bin/claude-check git-remote)",
    "Bash(bin/claude-record save *)",
    "Bash(bin/claude-record baseline *)",
    "Bash(bin/claude-record verify *)",
]

ADDED_DENY = [
    "Edit(./.claude/settings.local.json)",
    "Edit(/.claude/settings.local.json)",
    "Edit(~/.claude/settings.json)",
    "Edit(~/.claude/settings.local.json)",
]

ISSUE = "-R b2bananaman-pixel/smile_coach"
CODE = "-R b2bananaman-pixel/SmileCoach-Projects"
TEST_CMD = ("docker compose -f docker-compose.yml run --rm -e RAILS_ENV=test -e GROQ_API_KEY= -e http_proxy=http://127.0.0.1:9 "
            "-e https_proxy=http://127.0.0.1:9 -e no_proxy=db,localhost,127.0.0.1 web bin/rails test")
RUBOCOP_CMD = "docker compose -f docker-compose.yml run --rm -e GROQ_API_KEY= web bin/rubocop"

ALLOW_CASES = [
    "gh issue view %s 94 --json title,state" % ISSUE,
    "gh pr checks %s 143" % CODE,
    "gh run view %s 46317103467" % CODE,
    "gh pr view %s 143 --json headRefOid" % CODE,
    "python3 -I -B -m unittest discover -s test/claude",
    "bin/claude-check main-protection",
    "bin/claude-check production-up",
    "bin/claude-check git-remote",
    "bin/claude-record save 94 note.md /tmp/claude-1000/s/note.md",
    "bin/claude-record baseline 94 pr2",
    "bin/claude-record verify 94 pr2",
    TEST_CMD,
    RUBOCOP_CMD,
    "git status",
    "git diff --cached --stat",
    "git add test/claude/test_settings.py",
    'git commit -m "docs: x" -m "Co-Authored-By: Claude <noreply@anthropic.com>"',
    "git push -u origin chore/issue-94-hook-registration",
]

ASK_CASES = [
    # kept as ask (PO decision)
    "gh api --method GET repos/b2bananaman-pixel/SmileCoach-Projects/branches/main/protection",
    "curl -sS https://example.invalid/up",
    "gh issue comment %s 94 --body-file /tmp/claude-1000/s/c.md" % ISSUE,
    "gh pr merge %s 1 --merge --match-head-commit abc" % CODE,
    "rm x.txt",
    "chmod 755 x",
    "bin/rubocop -a",
    # git config / remote / global options / refs
    "git config --get remote.origin.url",
    "git config user.name x",
    "git remote -v",
    "git remote set-url origin https://example.invalid/x.git",
    "git -c core.sshCommand=x fetch origin",
    "git update-ref refs/remotes/origin/main HEAD",
    "git symbolic-ref HEAD refs/heads/main",
    "git replace aaaa bbbb",
    "git reflog expire --all",
    # colon refspecs to the allowed prefixes or refs/
    "git push origin :chore/x",
    "git push origin HEAD:chore/x",
    "git push -u origin chore/a:feature/b",
    "git push origin chore/a:refs/tags/x",
    # gh operations outside the allow list
    "gh issue delete %s 1" % ISSUE,
    "gh issue transfer %s 1 other/repo" % ISSUE,
    "gh issue pin %s 1" % ISSUE,
    "gh issue lock %s 1" % ISSUE,
    "gh issue develop %s 1" % ISSUE,
    "gh pr review %s 1 --approve" % CODE,
    "gh pr ready %s 1" % CODE,
    "gh pr reopen %s 1" % CODE,
    "gh pr checkout %s 1" % CODE,
    "gh run delete %s 1" % CODE,
    "gh cache delete %s --all" % CODE,
    "gh repo create x --public",
    "gh repo fork b2bananaman-pixel/SmileCoach-Projects",
    "gh repo set-default other/repo",
    "gh repo sync",
    "gh repo rename y",
    "gh repo archive b2bananaman-pixel/SmileCoach-Projects",
    "gh auth status",
    "gh auth login",
    # URL / multiple repositories
    "gh pr view https://github.com/other/repo/pull/1",
    "gh issue view %s 1 -R other/repo" % ISSUE,
    "gh pr view %s 1 --repo other/repo" % CODE,
    # Bash writes to protected files
    "sed -i s/a/b/ bin/claude-check",
    "echo x > bin/claude-record",
    "tee bin/claude-check",
    "cp /tmp/x .claude/settings.json",
    "echo x >> .claude/hooks/guard_bash.py",
    "git add .claude/settings.json",
    "echo x > .git/config",
]

DENY_CASES = [
    "git push --force origin chore/x",
    "git push -f origin chore/x",
    "git push origin main",
    "git push origin chore/x:main",
    "git push origin +chore/x",
    "git reset --hard origin/main",
    "git clean -fd",
    "git branch -D chore/x",
    "git add -A",
    "git add .",
    "git add smilecoach_app_development_backup.sql",
    "gh pr merge %s 1 --merge --admin" % CODE,
    "gh auth token",
    "docker compose -f docker-compose.yml run --rm web bin/rails db:drop",
    "docker volume rm smile_coach_app_db",
    "curl -X POST https://example.invalid/x",
]

# Not matched by any rule: left to auto mode / the normal permission prompt (and to the hook).
NONE_CASES = [
    "python3 -I -m unittest discover -s test/claude",
    "bin/claude-check other",
    "bin/claude-check git-remote extra",
    "gh repo view b2bananaman-pixel/SmileCoach-Projects",
    "bash /home/mayumi/.local/state/smilecoach-verification/issue-94/verify.sh",
    "bin/rubocop",
]


def _regex(pattern):
    return re.compile("^" + ".*".join(re.escape(part) for part in pattern.split("*")) + "$", re.S)


def decide(perm, command):
    def hit(kind):
        return any(r.startswith("Bash(") and _regex(r[5:-1]).match(command) for r in perm[kind])
    for kind in ("deny", "ask", "allow"):
        if hit(kind):
            return kind
    return "none"


class TestSettings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SETTINGS) as f:
            cls.data = json.load(f)
        cls.perm = cls.data["permissions"]

    def test_counts_and_duplicates(self):
        self.assertEqual((60, 158, 113), tuple(len(self.perm[k]) for k in ("allow", "ask", "deny")))
        rules = [r for k in ("allow", "ask", "deny") for r in self.perm[k]]
        self.assertEqual(len(rules), len(set(rules)))
        self.assertFalse(any(r.endswith(":*)") for r in rules), "legacy :* syntax")

    def test_original_rules_are_kept_unchanged(self):
        for kind, (count, digest) in ORIGINAL.items():
            head = self.perm[kind][:count]
            self.assertEqual(digest, hashlib.sha256(json.dumps(head, ensure_ascii=False).encode()).hexdigest(), kind)

    def test_added_allow_and_deny(self):
        self.assertEqual(ADDED_ALLOW, self.perm["allow"][53:])
        self.assertEqual(ADDED_DENY, self.perm["deny"][109:])

    def test_no_broad_allow(self):
        forbidden = ["Bash(*)", "Bash", "Bash(gh *)", "Bash(git *)", "Bash(python3 *)", "Bash(python *)",
                     "Bash(bash *)", "Bash(sh *)", "Bash(curl *)", "Bash(docker *)", "Bash(docker compose *)",
                     "Bash(gh api *)", "Bash(sed *)", "Bash(cat *)", "Bash(sha256sum *)", "Bash(git commit -F *)",
                     "Bash(bin/claude-check *)", "Bash(bin/claude-record *)", "Bash(gh issue comment *)",
                     "Bash(git config *)", "Bash(git remote *)", "Bash(chmod *)", "Bash(rm *)", "Read(//**)", "Read(~/**)"]
        for rule in forbidden:
            self.assertNotIn(rule, self.perm["allow"])
        self.assertNotIn("defaultMode", self.perm)
        self.assertNotIn("disableAllHooks", self.data)
        self.assertNotIn("additionalDirectories", self.perm)

    def test_required_deny_and_ask(self):
        for rule in ["Bash(git push *--force*)", "Bash(git push *:main*)", "Bash(git push * main)", "Bash(git reset --hard*)",
                     "Bash(git clean*)", "Bash(git branch -D *)", "Bash(git add -A*)", "Bash(git add .)", "Bash(gh * --admin*)",
                     "Bash(gh auth token*)", "Bash(*db:drop*)", "Bash(*db:reset*)", "Bash(*RAILS_ENV=production*)",
                     "Bash(*DATABASE_URL*)", "Bash(docker volume rm *)", "Read(**/.env)", "Read(./config/master.key)"]:
            self.assertIn(rule, self.perm["deny"])
        for rule in ["Bash(gh pr merge *)", "Bash(gh issue close *)", "Bash(gh issue create *)", "Bash(gh api *)",
                     "Bash(curl *)", "Bash(git -C *)", "Bash(git branch -d *)", "Bash(git push origin --delete *)",
                     "Bash(gh issue comment *)", "Bash(chmod *)", "Bash(rm *)", "Bash(git config*)", "Bash(git remote *)",
                     "Edit(./.claude/settings.json)", "Edit(./.claude/hooks/**)", "Edit(./bin/claude-check)",
                     "Edit(./bin/claude-record)", "Edit(./.git/**)"]:
            self.assertIn(rule, self.perm["ask"])

    def test_hook_registration(self):
        self.assertEqual({"PreToolUse"}, set(self.data["hooks"]))
        entries = self.data["hooks"]["PreToolUse"]
        self.assertEqual(1, len(entries))
        self.assertEqual("Bash", entries[0]["matcher"])
        self.assertEqual(
            [{"type": "command", "command": helpers.HOOK_COMMAND, "timeout": 10, "onFailure": "block"}],
            entries[0]["hooks"],
        )

    def test_registration_command_is_fail_closed(self):
        self.assertIn("origin/main:.claude/hooks/guard_bash.py", helpers.HOOK_COMMAND)
        self.assertIn("python3 -I -c", helpers.HOOK_COMMAND)
        self.assertEqual(3, helpers.HOOK_COMMAND.count("|| exit 2"))
        self.assertIn('[ -n "$s" ]', helpers.HOOK_COMMAND)
        hook = helpers.load(helpers.HOOK_PATH, "guard_bash_for_settings")
        self.assertLess(hook.SELF_TIMEOUT, self.data["hooks"]["PreToolUse"][0]["hooks"][0]["timeout"])

    def test_representative_cases(self):
        for kind, cases in (("allow", ALLOW_CASES), ("ask", ASK_CASES), ("deny", DENY_CASES), ("none", NONE_CASES)):
            for command in cases:
                with self.subTest(command=command):
                    self.assertEqual(kind, decide(self.perm, command))

    def test_hook_does_not_ask_on_allowed_read_and_test_commands(self):
        hook = helpers.load(helpers.HOOK_PATH, "guard_bash_for_settings_cases")
        commands = [c for c in ALLOW_CASES if c.startswith(("gh ", "python3 ", "docker ", "git status", "git diff", "git add "))]
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(hook.NONE, hook.decide(command, helpers.ROOT, helpers.ROOT).level)


if __name__ == "__main__":
    unittest.main()
