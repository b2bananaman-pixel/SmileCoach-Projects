"""Tests for bin/claude-record (smile_coach#94). Uses a temporary home and temporary source folder."""

import os
import stat
import subprocess
import tempfile
import unittest

import helpers

record = helpers.load(helpers.RECORD_PATH, "claude_record")


def mode(path):
    return stat.S_IMODE(os.lstat(path).st_mode)


class RecordCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        self.src_root = os.path.join(self.tmp.name, "scratch")
        os.makedirs(self.home)
        os.makedirs(self.src_root)
        self.base = os.path.join(self.home, ".local", "state", "smilecoach-verification")

    def tearDown(self):
        self.tmp.cleanup()

    def src(self, name="note.md", content="result=PASS\n", raw=None):
        path = os.path.join(self.src_root, name)
        with open(path, "wb") as f:
            f.write(raw if raw is not None else content.encode())
        return path

    def save(self, name, src, issue="94"):
        return record.cmd_save(issue, name, src, home=self.home, allowed_root=self.src_root)


class TestSave(RecordCase):
    def test_saves_new_private_file(self):
        lines = self.save("check.md", self.src())
        dest = os.path.join(self.base, "issue-94", "records", "check.md")
        with open(dest) as f:
            self.assertEqual("result=PASS\n", f.read())
        self.assertEqual(0o600, mode(dest))
        for d in (self.base, os.path.dirname(os.path.dirname(dest)), os.path.dirname(dest)):
            self.assertEqual(0o700, mode(d))
        self.assertIn("saved=issue-94/records/check.md", lines)
        self.assertEqual([], [n for n in os.listdir(os.path.dirname(dest)) if n.startswith(".partial")])

    def test_never_overwrites(self):
        self.save("check.md", self.src())
        with self.assertRaises(record.RecordError):
            self.save("check.md", self.src(content="other\n"))
        with open(os.path.join(self.base, "issue-94", "records", "check.md")) as f:
            self.assertEqual("result=PASS\n", f.read())

    def test_rejects_bad_names_and_issue_numbers(self):
        src = self.src()
        for name in ("../x.md", "x/y.md", "/tmp/x.md", ".hidden.md", "X.md", "x.sh", "x", "x.md.sh", "a" * 60 + ".md"):
            with self.subTest(name=name):
                with self.assertRaises(record.RecordError):
                    self.save(name, src)
        for issue in ("0", "-1", "94/../92", "abc", "123456", ""):
            with self.subTest(issue=issue):
                with self.assertRaises(record.RecordError):
                    self.save("x.md", src, issue=issue)

    def test_rejects_unsafe_sources(self):
        outside = os.path.join(self.tmp.name, "outside.md")
        with open(outside, "w") as f:
            f.write("x\n")
        link = os.path.join(self.src_root, "link.md")
        os.symlink(outside, link)
        os.mkdir(os.path.join(self.src_root, "dir.md"))
        cases = [outside, link, os.path.join(self.src_root, "dir.md"), "relative.md",
                 os.path.join(self.src_root, "..", "outside.md"), os.path.join(self.src_root, "missing.md")]
        for path in cases:
            with self.subTest(path=path):
                with self.assertRaises((record.RecordError, OSError)):
                    self.save("x.md", path)
        self.assertFalse(os.path.exists(os.path.join(self.base, "issue-94", "records", "x.md")))

    def test_rejects_secret_like_and_binary_content(self):
        fake_key = "gsk_" + "A" * 24
        fake_db = "postgres://user:" + "pw" + "@db.example.invalid/x"
        for i, raw in enumerate([("key=%s\n" % fake_key).encode(), ("url %s\n" % fake_db).encode(),
                                 ("password = %s\n" % ("x" * 16)).encode(), b"\xff\xfe\x00bin",
                                 b"a" * (record.MAX_BYTES + 1)]):
            with self.subTest(case=i):
                with self.assertRaises(record.RecordError):
                    self.save("s%d.md" % i, self.src("s%d.md" % i, raw=raw))
                self.assertFalse(os.path.exists(os.path.join(self.base, "issue-94", "records", "s%d.md" % i)))

    def test_symlinked_record_directories_are_rejected(self):
        elsewhere = os.path.join(self.tmp.name, "elsewhere")
        os.makedirs(elsewhere, mode=0o700)
        os.makedirs(self.base, mode=0o700)
        os.chmod(self.base, 0o700)
        os.symlink(elsewhere, os.path.join(self.base, "issue-94"))
        with self.assertRaises(record.RecordError):
            self.save("x.md", self.src())
        self.assertEqual([], os.listdir(elsewhere))

    def test_symlinked_parent_is_rejected(self):
        real_state = os.path.join(self.tmp.name, "state-real")
        os.makedirs(os.path.join(self.home, ".local"))
        os.makedirs(real_state)
        os.symlink(real_state, os.path.join(self.home, ".local", "state"))
        with self.assertRaises(record.RecordError):
            self.save("x.md", self.src())
        self.assertEqual([], os.listdir(real_state))

    def test_non_private_verification_dir_is_rejected(self):
        os.makedirs(self.base)
        os.chmod(self.base, 0o755)
        with self.assertRaises(record.RecordError):
            self.save("x.md", self.src())

    def test_existing_records_are_kept(self):
        self.save("a.md", self.src())
        self.save("b.md", self.src(content="b\n"))
        names = sorted(os.listdir(os.path.join(self.base, "issue-94", "records")))
        self.assertEqual(["a.md", "b.md"], names)

    def test_cli_usage(self):
        for argv in (["r"], ["r", "save", "94", "x.md"], ["r", "delete", "94", "x"], ["r", "save", "94", "x.md", "/tmp/a", "extra"]):
            with self.subTest(argv=argv):
                self.assertEqual(64, record.main(argv))
        with open(helpers.RECORD_PATH) as f:
            self.assertEqual("#!/usr/bin/python3 -I\n", f.readline())


class TestBaseline(RecordCase):
    def setUp(self):
        super().setUp()
        self.repo = helpers.TempRepo()
        self._old_home = os.environ.get("HOME")
        os.environ["HOME"] = self.repo.home
        with open(os.path.join(self.repo.path, ".gitignore"), "w") as f:
            f.write(".env\n.claude/worktrees/\n")
        with open(os.path.join(self.repo.path, "keep.bak"), "w") as f:
            f.write("backup\n")
        with open(os.path.join(self.repo.path, ".env"), "w") as f:
            f.write("DUMMY=1\n")
        wt = os.path.join(self.repo.path, ".claude", "worktrees", "wt", "tmp")
        os.makedirs(wt)
        with open(os.path.join(wt, "cache"), "w") as f:
            f.write("c\n")

    def tearDown(self):
        os.environ["HOME"] = self._old_home
        self.repo.cleanup()
        super().tearDown()

    def test_baseline_then_verify_passes(self):
        lines = record.cmd_baseline("94", "pre", root=self.repo.path, home=self.home)
        self.assertIn("protected=3", lines)  # .gitignore, keep.bak, worktree cache
        self.assertIn("ignored=1", lines)
        bdir = os.path.join(self.base, "issue-94", "baseline-pre")
        self.assertEqual(0o700, mode(bdir))
        for name in os.listdir(bdir):
            self.assertEqual(0o600, mode(os.path.join(bdir, name)))
        with open(os.path.join(bdir, "ignored.sha256")) as f:
            self.assertNotIn("DUMMY", f.read())
        self.assertIn("untracked=2", record.cmd_verify("94", "pre", root=self.repo.path, home=self.home))

    def test_changes_are_detected(self):
        record.cmd_baseline("94", "pre", root=self.repo.path, home=self.home)
        with open(os.path.join(self.repo.path, "keep.bak"), "a") as f:
            f.write("changed\n")
        with self.assertRaises(record.RecordError) as ctx:
            record.cmd_verify("94", "pre", root=self.repo.path, home=self.home)
        self.assertIn("protected.sha256", str(ctx.exception))

    def test_new_untracked_file_is_detected(self):
        record.cmd_baseline("94", "pre", root=self.repo.path, home=self.home)
        with open(os.path.join(self.repo.path, "new.txt"), "w") as f:
            f.write("n\n")
        with self.assertRaises(record.RecordError):
            record.cmd_verify("94", "pre", root=self.repo.path, home=self.home)

    def test_baseline_is_not_overwritten_and_tampering_is_detected(self):
        record.cmd_baseline("94", "pre", root=self.repo.path, home=self.home)
        with self.assertRaises(record.RecordError):
            record.cmd_baseline("94", "pre", root=self.repo.path, home=self.home)
        target = os.path.join(self.base, "issue-94", "baseline-pre", "untracked.txt")
        os.chmod(target, 0o600)
        with open(target, "a") as f:
            f.write("tampered\n")
        with self.assertRaises(record.RecordError):
            record.cmd_verify("94", "pre", root=self.repo.path, home=self.home)

    def test_missing_baseline_fails(self):
        with self.assertRaises(record.RecordError):
            record.cmd_verify("94", "none", root=self.repo.path, home=self.home)


if __name__ == "__main__":
    unittest.main()
