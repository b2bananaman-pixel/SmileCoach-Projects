"""Invariants of .claude/settings.json (smile_coach#94, PR 1: settings are not changed yet)."""

import json
import os
import unittest

import helpers

SETTINGS = os.path.join(helpers.ROOT, ".claude", "settings.json")


class TestSettings(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(SETTINGS) as f:
            cls.data = json.load(f)
        cls.perm = cls.data["permissions"]

    def test_counts_and_duplicates(self):
        self.assertEqual((53, 80, 109), tuple(len(self.perm[k]) for k in ("allow", "ask", "deny")))
        rules = [r for k in ("allow", "ask", "deny") for r in self.perm[k]]
        self.assertEqual(len(rules), len(set(rules)))
        self.assertFalse(any(r.endswith(":*)") for r in rules), "legacy :* syntax")

    def test_no_broad_allow(self):
        forbidden = ["Bash(*)", "Bash", "Bash(gh *)", "Bash(git *)", "Bash(python3 *)", "Bash(python *)",
                     "Bash(bash *)", "Bash(sh *)", "Bash(curl *)", "Bash(docker *)", "Bash(docker compose *)",
                     "Bash(gh api *)", "Bash(sed *)", "Bash(cat *)", "Bash(sha256sum *)", "Bash(git commit -F *)"]
        for rule in forbidden:
            self.assertNotIn(rule, self.perm["allow"])
        self.assertNotIn("defaultMode", self.perm)
        self.assertNotIn("disableAllHooks", self.data)

    def test_required_deny_and_ask(self):
        for rule in ["Bash(git push *--force*)", "Bash(git push *:main*)", "Bash(git push * main)", "Bash(git reset --hard*)",
                     "Bash(git clean*)", "Bash(git branch -D *)", "Bash(git add -A*)", "Bash(git add .)", "Bash(gh * --admin*)",
                     "Bash(gh auth token*)", "Bash(*db:drop*)", "Bash(*db:reset*)", "Bash(*RAILS_ENV=production*)",
                     "Bash(*DATABASE_URL*)", "Bash(docker volume rm *)", "Read(**/.env)", "Read(./config/master.key)"]:
            self.assertIn(rule, self.perm["deny"])
        for rule in ["Bash(gh pr merge *)", "Bash(gh issue close *)", "Bash(gh issue create *)", "Bash(gh api *)",
                     "Bash(curl *)", "Bash(git -C *)", "Bash(git branch -d *)", "Bash(git push origin --delete *)"]:
            self.assertIn(rule, self.perm["ask"])

    def test_hook_not_registered_in_pr1(self):
        self.assertNotIn("hooks", self.data)

    def test_planned_registration_command_is_fail_closed(self):
        self.assertIn("origin/main:.claude/hooks/guard_bash.py", helpers.HOOK_COMMAND)
        self.assertEqual(3, helpers.HOOK_COMMAND.count("|| exit 2"))
        self.assertIn('[ -n "$s" ]', helpers.HOOK_COMMAND)


if __name__ == "__main__":
    unittest.main()
