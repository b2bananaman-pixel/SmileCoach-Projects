"""SmileCoach の Bash 用 PreToolUse フック（smile_coach#94）。

方針
- 返すのは「確認（ask）」か「停止（exit 2）」だけで、allow は返さない。
  設定（.claude/settings.json）の deny・ask・allow を弱めない、多層防御の1つ。
- 判定できない形・取得できない状態は、安全な側（ask または停止）に倒す。
- コマンドの文字列の照合であり、完全な防御ではない。
- 標準ライブラリだけを使い、ネットワークに接続しない。
- 登録は origin/main のこのファイルを `python3 -I -c` で実行する形にする（PR 2）。
"""

import json
import os
import re
import shlex
import signal
import subprocess
import sys

ISSUE_REPO = "b2bananaman-pixel/smile_coach"
CODE_REPO = "b2bananaman-pixel/SmileCoach-Projects"
OWN_REPOS = (ISSUE_REPO, CODE_REPO)
ORIGIN_URL = "https://github.com/b2bananaman-pixel/SmileCoach-Projects.git"
MAIN = "main"
BRANCH_RE = re.compile(r"^(feature|fix|docs|chore)/[A-Za-z0-9][A-Za-z0-9._-]*(/[A-Za-z0-9][A-Za-z0-9._-]*)*$")
DEDICATED_SCRIPTS = ("bin/claude-check", "bin/claude-record")
GIT_BIN = "/usr/bin/git"
GIT_TIMEOUT = 3
SELF_TIMEOUT = 5

NONE, ASK, DENY = 0, 1, 2

SENSITIVE_RE = re.compile(
    r"(^|/)(\.env(\..*)?|docker-compose\.override\.yml|master\.key|settings\.local\.json)$"
    r"|(^|/)credentials/[^/]*\.key$"
    r"|\.(bak|sql|dump|pem|p12|key)$|\.tar\.gz$|\.bak\b"
    r"|(^|/)\.claude/worktrees(/|$)"
)
PROTECTED_TEXT = (
    ".claude/settings.json",
    ".claude/settings.local.json",
    ".claude/hooks",
    "bin/claude-check",
    "bin/claude-record",
    ".git/",
    ".claude/settings",
)
READ_ONLY_PROGRAMS = {
    "cat", "head", "tail", "less", "grep", "egrep", "fgrep", "rg", "wc", "stat",
    "ls", "file", "sha256sum", "md5sum", "cmp", "diff", "test", "[", "echo", "printf",
}
GIT_READ_SUBS = {
    "status", "diff", "log", "show", "rev-parse", "ls-files", "ls-tree", "blame",
    "cat-file", "merge-base", "describe", "shortlog", "grep", "rev-list", "for-each-ref",
}
WRAPPERS = {
    "env", "command", "builtin", "exec", "nohup", "time", "nice", "stdbuf", "timeout",
    "xargs", "sudo", "doas", "watch", "eval", "bash", "sh", "zsh", "dash", "su",
    "script", "parallel", "find", "flock", "chroot", "unbuffer", "setsid", "ionice",
}
SEPARATORS = {";", "&&", "||", "|", "&", "|&", "(", ")", "\n", ";;", "&;"}
REDIRECTS = {">", ">>", ">|", "&>", "&>>", ">&", "<", "<<", "<<<", "<>", "<&"}
GH_REPO_GROUPS = {
    "issue": ISSUE_REPO,
    "pr": CODE_REPO, "run": CODE_REPO, "workflow": CODE_REPO, "release": CODE_REPO,
    "label": CODE_REPO, "cache": CODE_REPO, "secret": CODE_REPO, "variable": CODE_REPO,
    "ruleset": CODE_REPO, "attestation": CODE_REPO,
}
GH_SAFE_GROUPS = {"--version", "version", "help", "--help"}
GH_API_VALUE_OPTS = {
    "-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field", "--input",
    "-q", "--jq", "-t", "--template", "-p", "--preview", "--cache",
}
GH_REPO_VIEW_VALUE_OPTS = {"--json", "--jq", "-q", "--template", "-t", "--branch", "-b"}
UNSAFE_ENV = re.compile(r"^(GH_|GIT_|GITHUB_|PYTHON|LD_|HOME$|PATH$|XDG_)")

REASONS = {
    "parse": "コマンドを判定できない形のため確認します",
    "subst": "コマンドの置換・ヒアドキュメントを含むgit・ghのため確認します",
    "wrapper": "ラッパーやパス経由のgit・ghのため確認します",
    "env": "環境変数の前置きでgit・gh・専用スクリプトの動作が変わるため確認します",
    "cwd": "プロジェクトの外または判定できない場所でのgit・ghのため確認します",
    "gh_url": "ghにURLの引数があるため確認します",
    "gh_repo": "ghの対象リポジトリがSmileCoachの決められたリポジトリと一致しないため確認します",
    "gh_issue_norepo": "gh issueに対象リポジトリの指定がないため確認します",
    "gh_group": "対象リポジトリを判定できないghのため確認します",
    "git_global": "gitの全体オプションで対象や設定が変わるため確認します",
    "git_c_outside": "git -Cの対象がこのプロジェクトではないため確認します",
    "push_shape": "通常のPushの形ではないため確認します",
    "push_remote": "Push先のリモートが想定と一致しないため確認します",
    "push_delete": "ブランチの削除を伴うPushのため確認します",
    "commit_opts": "ファイルの読み込みや一括追加を伴うcommitのため確認します",
    "add_force": "強制またはワイルドカードの追加のため確認します",
    "git_config": "Gitの設定の変更または機密になりうる設定の表示のため確認します",
    "git_remote": "リモートの変更のため確認します",
    "git_ref": "参照や履歴を直接変更する操作のため確認します",
    "pull_main": "main上での通常と異なるpullのため確認します",
    "protected": "設定・フック・専用スクリプト・Gitの内部ファイルに触れる操作のため確認します",
    "deny_main": "main上での書き込み操作は禁止されています",
    "deny_push_main": "mainへのPushは禁止されています",
    "deny_force": "強制Push・ミラー・全ブランチのPushは禁止されています",
    "deny_sensitive": "機密ファイル・バックアップを含むコミットは禁止されています",
    "deny_git_state": "Gitの状態を取得できないため停止します",
    "deny_script": "専用スクリプトがorigin/mainの内容と一致しないため停止します",
    "deny_input": "フックの入力を読み取れないため停止します",
}


class Result:
    def __init__(self):
        self.level = NONE
        self.reason = ""

    def add(self, level, key):
        if level > self.level:
            self.level = level
            self.reason = REASONS[key]


def _git_env():
    env = {k: v for k, v in os.environ.items() if not UNSAFE_ENV.match(k)}
    env["PATH"] = "/usr/bin:/bin"
    env["HOME"] = os.environ.get("HOME", "/nonexistent")
    env["GIT_CONFIG_NOSYSTEM"] = "1"
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_TERMINAL_PROMPT"] = "0"
    env["LC_ALL"] = "C"
    return env


def run_git(repo, args):
    """Run a read-only git command. Returns (ok, stdout_bytes)."""
    cmd = [GIT_BIN, "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-C", repo] + args
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=GIT_TIMEOUT, env=_git_env(), stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False, b""
    return p.returncode == 0, p.stdout


def find_substitutions(command):
    """Return True if $(...), backticks, <(...), >(...) or heredocs appear outside single quotes."""
    i, n = 0, len(command)
    single = double = False
    while i < n:
        c = command[i]
        if c == "\\" and not single:
            i += 2
            continue
        if c == "'" and not double:
            single = not single
        elif c == '"' and not single:
            double = not double
        elif not single:
            two = command[i:i + 2]
            if two == "$(" or c == "`":
                return True
            if not double and two in ("<(", ">(", "<<"):
                return True
        i += 1
    return False


def normalize_newlines(command):
    """Turn unquoted newlines into ';' and drop backslash-newline continuations."""
    out, i, n = [], 0, len(command)
    single = double = False
    while i < n:
        c = command[i]
        if c == "\\" and not single and i + 1 < n:
            if command[i + 1] == "\n":
                i += 2
                continue
            out.append(command[i:i + 2])
            i += 2
            continue
        if c == "'" and not double:
            single = not single
        elif c == '"' and not single:
            double = not double
        elif c == "\n" and not single and not double:
            out.append(";")
            i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def tokenize(command):
    lex = shlex.shlex(normalize_newlines(command), posix=True, punctuation_chars=";&|()<>")
    lex.whitespace_split = True
    lex.commenters = ""
    tokens = []
    for tok in lex:
        tokens.append(tok)
    return tokens


def split_segments(tokens):
    """Split tokens into segments (lists of words) and collect redirect targets."""
    segments, current, redirect_targets = [], [], []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in SEPARATORS:
            if current:
                segments.append(current)
            current = []
            i += 1
            continue
        if tok in REDIRECTS or (tok.startswith(">") or tok.startswith("<")) and set(tok) <= set("<>&|"):
            if current and current[-1].isdigit():
                current.pop()
            if i + 1 < len(tokens):
                redirect_targets.append(tokens[i + 1])
            i += 2
            continue
        current.append(tok)
        i += 1
    if current:
        segments.append(current)
    return segments, redirect_targets


def strip_assignments(words):
    names = []
    i = 0
    while i < len(words) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[i]):
        names.append(words[i].split("=", 1)[0])
        i += 1
    return names, words[i:]


def strip_option_values(args, value_opts):
    out, i = [], 0
    while i < len(args):
        if args[i] in value_opts:
            i += 2
            continue
        out.append(args[i])
        i += 1
    return out


def inside(path, root):
    path = os.path.realpath(path)
    root = os.path.realpath(root)
    return path == root or path.startswith(root + os.sep)


def mentions_protected(word):
    return any(p in word for p in PROTECTED_TEXT) or "/.claude/settings" in word


def is_git_or_gh(word):
    base = word.rsplit("/", 1)[-1]
    return base in ("git", "gh") or word.startswith("git ") or word.startswith("gh ") or " git " in word or " gh " in word


class Analyzer:
    def __init__(self, project, cwd):
        self.project = os.path.realpath(project)
        self.cwd = cwd if cwd and os.path.isabs(cwd) else self.project
        self.cwd_known = True
        self.res = Result()
        self._branch_cache = {}

    # ---- helpers -------------------------------------------------------
    def current_branch(self, repo):
        if repo not in self._branch_cache:
            ok, out = run_git(repo, ["symbolic-ref", "--quiet", "--short", "HEAD"])
            if ok:
                self._branch_cache[repo] = ("ok", out.decode("utf-8", "replace").strip())
            else:
                ok2, _ = run_git(repo, ["rev-parse", "--git-dir"])
                self._branch_cache[repo] = ("detached", None) if ok2 else ("error", None)
        return self._branch_cache[repo]

    def in_project(self, path):
        return inside(path, self.project) and not inside(path, os.path.join(self.project, ".claude", "worktrees"))

    # ---- entry ---------------------------------------------------------
    def analyze(self, command):
        if not command.strip():
            return self.res
        relevant = re.search(r"(^|[^A-Za-z0-9_.-])(git|gh)([^A-Za-z0-9_.-]|$)", command) or any(
            p in command for p in PROTECTED_TEXT
        )
        if len(command) > 10000:
            if relevant:
                self.res.add(ASK, "parse")
            return self.res
        if relevant and find_substitutions(command):
            self.res.add(ASK, "subst")
        try:
            tokens = tokenize(command)
        except ValueError:
            if relevant:
                self.res.add(ASK, "parse")
            return self.res
        segments, redirect_targets = split_segments(tokens)
        for target in redirect_targets:
            if mentions_protected(target):
                self.res.add(ASK, "protected")
        for words in segments:
            self.segment(words)
        return self.res

    def segment(self, words):
        names, words = strip_assignments(words)
        if not words:
            return
        prog = words[0]
        base = prog.rsplit("/", 1)[-1]

        if prog in ("cd", "pushd"):
            target = words[1] if len(words) > 1 else os.environ.get("HOME", "/")
            if "$" in target or "`" in target or target.startswith("~") and target not in ("~",) and not target.startswith("~/"):
                self.cwd_known = False
                return
            target = os.path.expanduser(target)
            self.cwd = os.path.normpath(os.path.join(self.cwd, target))
            return
        if prog in ("popd",):
            self.cwd_known = False
            return

        script = self.dedicated_script(prog)
        if script:
            if names:
                self.res.add(ASK, "env")
            self.check_script(script)
            return

        if base in ("git", "gh") and "/" in prog:
            self.res.add(ASK, "wrapper")
            return
        if prog not in ("git", "gh"):
            if prog in WRAPPERS or base in WRAPPERS:
                if any(is_git_or_gh(w) for w in words[1:]) or any(self.dedicated_script(w) for w in words[1:]):
                    self.res.add(ASK, "wrapper")
            if base not in READ_ONLY_PROGRAMS and any(mentions_protected(w) for w in words[1:]):
                self.res.add(ASK, "protected")
            return

        if any(UNSAFE_ENV.match(n) for n in names):
            self.res.add(ASK, "env")
        if not self.cwd_known or not self.in_project(self.cwd):
            self.res.add(ASK, "cwd")
        if prog == "gh":
            self.gh(words[1:])
        else:
            self.git(words[1:])

    # ---- dedicated scripts --------------------------------------------
    def dedicated_script(self, word):
        if not word or "$" in word:
            return None
        for rel in DEDICATED_SCRIPTS:
            candidates = {rel, "./" + rel, os.path.join(self.project, rel)}
            if word in candidates:
                return rel
            if self.cwd_known and os.path.isabs(self.cwd):
                if os.path.normpath(os.path.join(self.cwd, word)) == os.path.join(self.project, rel):
                    return rel
        return None

    def check_script(self, rel):
        path = os.path.join(self.project, rel)
        try:
            if os.path.islink(path) or os.path.islink(os.path.dirname(path)):
                self.res.add(DENY, "deny_script")
                return
            if os.path.realpath(path) != os.path.join(self.project, rel):
                self.res.add(DENY, "deny_script")
                return
            with open(path, "rb") as f:
                local = f.read()
        except OSError:
            self.res.add(DENY, "deny_script")
            return
        ok, committed = run_git(self.project, ["show", "origin/main:" + rel])
        if not ok or committed != local:
            self.res.add(DENY, "deny_script")

    # ---- gh ------------------------------------------------------------
    def gh(self, args):
        if any("github.com" in a or "://" in a for a in args):
            self.res.add(ASK, "gh_url")
        repos, i = [], 0
        while i < len(args):
            a = args[i]
            if a in ("-R", "--repo"):
                if i + 1 >= len(args):
                    self.res.add(ASK, "gh_repo")
                    return
                repos.append(args[i + 1])
                i += 2
                continue
            if a.startswith("--repo="):
                repos.append(a.split("=", 1)[1])
            elif a.startswith("-R") and len(a) > 2:
                repos.append(a[2:])
            i += 1
        if not args:
            return
        group = args[0]
        if group in GH_SAFE_GROUPS:
            return
        if len(repos) > 1:
            self.res.add(ASK, "gh_repo")
        if group == "auth":
            if len(args) < 2 or args[1] != "status":
                self.res.add(ASK, "gh_group")
            return
        if group == "repo":
            self.gh_repo_view(args[1:], repos)
            return
        if group == "api":
            self.gh_api(args[1:], repos)
            return
        expected = GH_REPO_GROUPS.get(group)
        if expected is None:
            self.res.add(ASK, "gh_group")
            return
        for r in repos:
            if r != expected:
                self.res.add(ASK, "gh_repo")
        if group == "issue" and not repos:
            sub = args[1] if len(args) > 1 else ""
            if sub not in ("--help", "-h", "help"):
                self.res.add(ASK, "gh_issue_norepo")

    def gh_repo_view(self, args, repos):
        if not args or args[0] != "view" or repos:
            self.res.add(ASK, "gh_group")
            return
        positional, i = [], 1
        while i < len(args):
            a = args[i]
            if a in GH_REPO_VIEW_VALUE_OPTS:
                i += 2
                continue
            if not a.startswith("-"):
                positional.append(a)
            i += 1
        if len(positional) > 1 or any(p not in OWN_REPOS for p in positional):
            self.res.add(ASK, "gh_repo")

    def gh_api(self, args, repos):
        if repos:
            self.res.add(ASK, "gh_repo")
        endpoint, i = None, 0
        while i < len(args):
            a = args[i]
            if a in ("--hostname",) or a.startswith("--hostname="):
                self.res.add(ASK, "gh_repo")
            if a in GH_API_VALUE_OPTS:
                i += 2
                continue
            if not a.startswith("-") and endpoint is None:
                endpoint = a
            i += 1
        if endpoint is None:
            self.res.add(ASK, "gh_group")
            return
        ep = endpoint.lstrip("/")
        if ep.startswith("repos/{owner}/{repo}"):
            return
        m = re.match(r"^repos/([^/?#]+)/([^/?#]+)(/|$|\?)", ep)
        if not m or "%s/%s" % (m.group(1), m.group(2)) not in OWN_REPOS:
            self.res.add(ASK, "gh_repo")

    # ---- git -----------------------------------------------------------
    def git(self, args):
        repo = self.cwd
        i = 0
        while i < len(args):
            a = args[i]
            if a == "-C":
                if i + 1 >= len(args) or "$" in args[i + 1]:
                    self.res.add(ASK, "git_c_outside")
                    return
                repo = os.path.normpath(os.path.join(repo, os.path.expanduser(args[i + 1])))
                if not self.in_project(repo):
                    self.res.add(ASK, "git_c_outside")
                i += 2
                continue
            if a in ("-c", "--config-env") or a.startswith("--config-env=") or a.startswith(
                ("--git-dir", "--work-tree", "--namespace", "--exec-path", "--super-prefix")
            ) or a == "--bare":
                self.res.add(ASK, "git_global")
                i += 2 if a in ("-c", "--config-env", "--git-dir", "--work-tree", "--namespace") else 1
                continue
            if a.startswith("-"):
                i += 1
                continue
            break
        if i >= len(args):
            return
        sub, rest = args[i], args[i + 1:]

        scan = strip_option_values(rest, {"-m", "--message", "--author", "--date"})
        if any(mentions_protected(w) for w in scan) and sub not in GIT_READ_SUBS:
            self.res.add(ASK, "protected")

        if sub in ("commit", "merge", "rebase", "cherry-pick", "revert", "am", "push", "pull"):
            state, branch = self.current_branch(repo)
            if state == "error":
                self.res.add(DENY, "deny_git_state")
                return
            on_main = state == "ok" and branch == MAIN
            if sub == "push":
                self.git_push(repo, rest, branch if state == "ok" else None)
                return
            if sub == "pull":
                if on_main and rest != ["--ff-only", "origin", MAIN]:
                    self.res.add(ASK, "pull_main")
                return
            if on_main:
                self.res.add(DENY, "deny_main")
                return
            if sub == "commit":
                self.git_commit(repo, rest)
            return
        if sub == "add":
            self.git_add(rest)
        elif sub == "config":
            self.git_config(rest)
        elif sub == "remote":
            if rest and rest[0] not in ("-v", "--verbose", "get-url"):
                self.res.add(ASK, "git_remote")
        elif sub in ("update-ref", "replace", "filter-branch", "filter-repo", "gc", "prune", "fast-import"):
            self.res.add(ASK, "git_ref")
        elif sub == "symbolic-ref" and len([a for a in rest if not a.startswith("-")]) >= 2:
            self.res.add(ASK, "git_ref")
        elif sub == "reflog" and rest and rest[0] in ("expire", "delete"):
            self.res.add(ASK, "git_ref")

    def git_push(self, repo, rest, branch):
        opts = [a for a in rest if a.startswith("-")]
        pos = [a for a in rest if not a.startswith("-")]
        for o in opts:
            if o.startswith("--force") or o in ("--mirror", "--all") or (
                not o.startswith("--") and "f" in o[1:]
            ):
                self.res.add(DENY, "deny_force")
        for r in pos[1:]:
            if r.startswith("+"):
                self.res.add(DENY, "deny_force")
            dst = r.split(":", 1)[1] if ":" in r else r
            dst = dst[len("refs/heads/"):] if dst.startswith("refs/heads/") else dst
            if dst == MAIN or r in (MAIN, "refs/heads/" + MAIN) or r.endswith(":" + MAIN):
                self.res.add(DENY, "deny_push_main")
        if self.res.level == DENY:
            return
        if any(o in ("-d", "--delete", "--prune") for o in opts) or any(r.startswith(":") for r in pos[1:]):
            self.res.add(ASK, "push_delete")
            return
        if branch == MAIN:
            self.res.add(DENY, "deny_main")
            return
        if any(o not in ("-u", "--set-upstream") for o in opts):
            self.res.add(ASK, "push_shape")
            return
        if len(pos) != 2 or pos[0] != "origin":
            self.res.add(ASK, "push_shape")
            return
        ref = pos[1]
        if ":" in ref or "*" in ref or ".." in ref or ref.endswith(".lock") or ref != branch or not BRANCH_RE.match(ref):
            self.res.add(ASK, "push_shape")
            return
        ok_url, url = run_git(repo, ["config", "--get", "remote.origin.url"])
        ok_push, _ = run_git(repo, ["config", "--get", "remote.origin.pushurl"])
        _, inst = run_git(repo, ["config", "--get-regexp", r"^url\..*\.(insteadof|pushinsteadof)$"])
        if not ok_url or url.decode("utf-8", "replace").strip() != ORIGIN_URL or ok_push or inst.strip():
            self.res.add(ASK, "push_remote")

    def git_commit(self, repo, rest):
        for a in rest:
            if a in ("-a", "--all", "-F", "--file", "-t", "--template", "--amend", "-i", "--include", "-o", "--only") or a.startswith(
                ("--file=", "--template=", "--all")
            ):
                self.res.add(ASK, "commit_opts")
            elif a.startswith("-") and not a.startswith("--") and len(a) > 2 and ("a" in a[1:] or "F" in a[1:]):
                self.res.add(ASK, "commit_opts")
        message_opts = {"-m", "--message", "-C", "-c", "--reuse-message", "--reedit-message", "--author", "--date", "--fixup", "--squash", "--cleanup"}
        paths, i = [], 0
        while i < len(rest):
            a = rest[i]
            if a in message_opts:
                i += 2
                continue
            if a == "--":
                paths.extend(rest[i + 1:])
                break
            if not a.startswith("-"):
                paths.append(a)
            i += 1
        if paths:
            self.res.add(ASK, "commit_opts")
            if any(SENSITIVE_RE.search(p) for p in paths):
                self.res.add(DENY, "deny_sensitive")
        ok, out = run_git(repo, ["diff", "--cached", "--name-only", "-z"])
        if not ok:
            self.res.add(DENY, "deny_git_state")
            return
        staged = [p for p in out.decode("utf-8", "replace").split("\0") if p]
        if any(SENSITIVE_RE.search(p) for p in staged):
            self.res.add(DENY, "deny_sensitive")

    def git_add(self, rest):
        for a in rest:
            if a in ("-f", "--force") or (a.startswith("-") and not a.startswith("--") and "f" in a[1:]):
                self.res.add(ASK, "add_force")
            elif not a.startswith("-"):
                if any(c in a for c in "*?["):
                    self.res.add(ASK, "add_force")
                if SENSITIVE_RE.search(a):
                    self.res.add(DENY, "deny_sensitive")

    def git_config(self, rest):
        write_flags = {"--add", "--unset", "--unset-all", "--replace-all", "--rename-section", "--remove-section", "-e", "--edit", "set", "unset", "rename-section", "remove-section", "edit"}
        list_flags = {"-l", "--list", "--get-regexp", "--show-origin", "list"}
        get_flags = {"--get", "--get-all", "get"}
        if any(a in write_flags for a in rest) or any(a in list_flags for a in rest):
            self.res.add(ASK, "git_config")
            return
        keys = [a for a in rest if not a.startswith("-") and a not in get_flags]
        if not any(a in get_flags for a in rest) and len(keys) != 1:
            self.res.add(ASK, "git_config")
            return
        if len(keys) != 1 or re.search(r"(url|credential|token|password|secret|extraheader|insteadof|helper)", keys[0], re.I):
            self.res.add(ASK, "git_config")


def decide(command, project, cwd):
    return Analyzer(project, cwd).analyze(command)


def emit(result):
    if result.level == DENY:
        sys.stderr.write("guard_bash: " + result.reason + "\n")
        sys.stderr.flush()
        os._exit(2)
    if result.level == ASK:
        out = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "ask",
                "permissionDecisionReason": "guard_bash: " + result.reason,
            }
        }
        sys.stdout.write(json.dumps(out, ensure_ascii=False))
        sys.stdout.flush()
    os._exit(0)


def deny_input():
    r = Result()
    r.add(DENY, "deny_input")
    emit(r)


def main():
    signal.signal(signal.SIGALRM, lambda *_: os._exit(2))
    signal.alarm(SELF_TIMEOUT)
    try:
        data = json.loads(sys.stdin.read())
    except Exception:
        deny_input()
        return
    if not isinstance(data, dict):
        deny_input()
        return
    if data.get("tool_name") != "Bash":
        os._exit(0)
    tool_input = data.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    project = os.environ.get("CLAUDE_PROJECT_DIR") or ""
    cwd = data.get("cwd") if isinstance(data.get("cwd"), str) else project
    if not isinstance(command, str) or not project or not os.path.isabs(project):
        deny_input()
        return
    emit(decide(command, project, cwd))


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except BaseException:
        os._exit(2)
