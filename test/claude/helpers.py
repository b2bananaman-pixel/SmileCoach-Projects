"""Shared helpers for the Claude Code guard tests (smile_coach#94). No network access."""

import importlib.machinery
import importlib.util
import os
import subprocess
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
HOOK_PATH = os.path.join(ROOT, ".claude", "hooks", "guard_bash.py")
CHECK_PATH = os.path.join(ROOT, "bin", "claude-check")
RECORD_PATH = os.path.join(ROOT, "bin", "claude-record")
ORIGIN_URL = "https://github.com/b2bananaman-pixel/SmileCoach-Projects.git"

# The registration command planned for PR 2 (runs the origin/main version of the hook).
HOOK_COMMAND = (
    's="$(git -C "${CLAUDE_PROJECT_DIR}" show origin/main:.claude/hooks/guard_bash.py)" || exit 2; '
    '[ -n "$s" ] || exit 2; python3 -I -c "$s" || exit 2'
)


def load(path, name):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def git_env(home):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({
        "HOME": home,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
    })
    return env


def git(repo, *args, home, check=True):
    return subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True, env=git_env(home), check=check)


class TempRepo:
    """A throwaway repository: main + chore/issue-94-x branch, origin URL set, origin/main ref present."""

    def __init__(self, origin_url=ORIGIN_URL):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        os.mkdir(self.home)
        self.path = os.path.join(self.tmp.name, "repo")
        os.mkdir(self.path)
        g = self.git
        g("init", "-q", "-b", "main")
        with open(os.path.join(self.path, "README"), "w") as f:
            f.write("x\n")
        g("add", "README")
        g("commit", "-q", "-m", "init")
        g("remote", "add", "origin", origin_url)
        g("update-ref", "refs/remotes/origin/main", "HEAD")

    def git(self, *args, check=True):
        return git(self.path, *args, home=self.home, check=check)

    def head(self):
        return self.git("rev-parse", "HEAD").stdout.strip()

    def refs(self):
        return self.git("for-each-ref", "--format=%(refname) %(objectname)").stdout

    def cleanup(self):
        self.tmp.cleanup()
