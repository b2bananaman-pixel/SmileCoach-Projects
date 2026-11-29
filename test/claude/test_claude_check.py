"""Tests for bin/claude-check (smile_coach#94). Network calls go only to a local dummy server."""

import http.server
import json
import os
import subprocess
import sys
import threading
import unittest

import helpers

check = helpers.load(helpers.CHECK_PATH, "claude_check")


class DummyHandler(http.server.BaseHTTPRequestHandler):
    log = []

    def _respond(self):
        DummyHandler.log.append((self.command, self.path))
        if self.path == "/up":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"BODY-SHOULD-NOT-BE-SHOWN")
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/elsewhere")
            self.end_headers()
        elif self.path == "/elsewhere":
            self.send_response(200)
            self.end_headers()
        else:
            self.send_response(500)
            self.end_headers()

    do_GET = _respond
    do_POST = _respond
    do_HEAD = _respond

    def log_message(self, *args):
        pass


class TestConstantsAndArgs(unittest.TestCase):
    def test_fixed_targets(self):
        self.assertEqual("https://smilecoach-projects.onrender.com/up", check.PRODUCTION_UP_URL)
        self.assertEqual("repos/b2bananaman-pixel/SmileCoach-Projects/branches/main/protection", check.PROTECTION_ENDPOINT)
        self.assertEqual(("main-protection", "production-up", "git-remote"), check.CHECKS)
        with open(helpers.CHECK_PATH) as f:
            self.assertEqual("#!/usr/bin/python3 -I\n", f.readline())

    def test_rejects_other_arguments(self):
        for argv in (["c"], ["c", "x"], ["c", "production-up", "extra"], ["c", "--url=https://example.invalid"],
                     ["c", "main-protection", "-X", "POST"]):
            with self.subTest(argv=argv):
                self.assertEqual(64, check.main(argv))

    def test_process_rejects_extra_arguments(self):
        p = subprocess.run([helpers.CHECK_PATH, "production-up", "https://example.invalid"], capture_output=True, text=True, timeout=30)
        self.assertEqual(64, p.returncode)

    def test_child_env_drops_redirecting_variables(self):
        old = dict(os.environ)
        try:
            os.environ.update({"GH_REPO": "x/y", "GH_HOST": "example.invalid", "https_proxy": "http://127.0.0.1:9",
                               "GIT_DIR": "/tmp", "PYTHONPATH": "/tmp", "LD_PRELOAD": "/tmp/x.so"})
            env = check.child_env()
        finally:
            os.environ.clear()
            os.environ.update(old)
        for k in ("GH_REPO", "GH_HOST", "https_proxy", "GIT_DIR", "PYTHONPATH", "LD_PRELOAD"):
            self.assertNotIn(k, env)
        self.assertEqual("/usr/bin:/bin", env["PATH"])


class TestMainProtection(unittest.TestCase):
    def test_get_only_fixed_endpoint_and_fixed_fields(self):
        calls = []
        body = {"required_status_checks": {"strict": True, "contexts": ["test", "lint", "scan_js", "scan_ruby"]},
                "required_pull_request_reviews": {"required_approving_review_count": 0},
                "enforce_admins": {"enabled": True}, "allow_force_pushes": {"enabled": False},
                "allow_deletions": {"enabled": False}, "url": "https://secret.invalid/should-not-print"}

        def runner(cmd, timeout):
            calls.append(cmd)
            return 0, json.dumps(body).encode()

        lines = check.main_protection(runner)
        self.assertEqual([["/usr/bin/gh", "api", "--method", "GET", check.PROTECTION_ENDPOINT]], calls)
        self.assertEqual(["checks=lint,scan_js,scan_ruby,test", "strict=True", "required_reviews=0",
                          "enforce_admins=True", "allow_force_pushes=False", "allow_deletions=False"], lines)
        self.assertNotIn("secret", " ".join(lines))

    def test_errors(self):
        with self.assertRaises(check.CheckError):
            check.main_protection(lambda c, t: (1, b""))
        with self.assertRaises(check.CheckError):
            check.main_protection(lambda c, t: (0, b"not json"))


class TestProductionUp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.HTTPServer(("127.0.0.1", 0), DummyHandler)
        cls.base = "http://127.0.0.1:%d" % cls.server.server_port
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        DummyHandler.log.clear()

    def test_200_passes_with_one_get_and_no_body(self):
        self.assertEqual(["status=200"], check.production_up(self.base + "/up"))
        self.assertEqual([("GET", "/up")], DummyHandler.log)

    def test_non_200_fails(self):
        with self.assertRaises(check.CheckError):
            check.production_up(self.base + "/broken")

    def test_redirect_is_not_followed(self):
        with self.assertRaises(check.CheckError):
            check.production_up(self.base + "/redirect")
        self.assertEqual([("GET", "/redirect")], DummyHandler.log)

    def test_proxy_environment_is_ignored(self):
        old = dict(os.environ)
        try:
            os.environ["http_proxy"] = os.environ["HTTP_PROXY"] = "http://127.0.0.1:9"
            self.assertEqual(["status=200"], check.production_up(self.base + "/up"))
        finally:
            os.environ.clear()
            os.environ.update(old)

    def test_unreachable_fails(self):
        with self.assertRaises(check.CheckError):
            check.production_up("http://127.0.0.1:9/up")


class TestGitRemote(unittest.TestCase):
    def setUp(self):
        self.repo = helpers.TempRepo()
        self._old = dict(os.environ)
        os.environ["HOME"] = self.repo.home

    def tearDown(self):
        os.environ.clear()
        os.environ.update(self._old)
        self.repo.cleanup()

    def test_expected_origin_passes_without_printing_url(self):
        lines = check.git_remote(root=self.repo.path)
        self.assertEqual(["origin_url_expected=True", "pushurl_set=False", "insteadof_set=False"], lines)
        self.assertNotIn("github.com", " ".join(lines))

    def test_redirections_fail(self):
        self.repo.git("config", "remote.origin.pushurl", "https://example.invalid/x.git")
        with self.assertRaises(check.CheckError):
            check.git_remote(root=self.repo.path)
        self.repo.git("config", "--unset", "remote.origin.pushurl")
        self.repo.git("config", "url.https://example.invalid/.insteadOf", "https://github.com/")
        with self.assertRaises(check.CheckError):
            check.git_remote(root=self.repo.path)
        self.repo.git("config", "--unset", "url.https://example.invalid/.insteadof")
        self.repo.git("remote", "set-url", "origin", "https://example.invalid/other.git")
        with self.assertRaises(check.CheckError):
            check.git_remote(root=self.repo.path)


if __name__ == "__main__":
    unittest.main()
