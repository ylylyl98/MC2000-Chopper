import shutil
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from launcher import git, update


@unittest.skipUnless(shutil.which("git"), "Git required")
class LauncherTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.remote = root / "upstream"
        self.remote.mkdir()
        self.local = root / "Shi's lab"
        git(self.remote, "init", "-b", "main")
        self.commit(self.remote, "first")
        git(root, "clone", str(self.remote), str(self.local))
        self.commit(self.remote, "second")

    @staticmethod
    def commit(repo, text):
        (repo / "sample").write_text(text)
        git(repo, "add", "sample")
        git(repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
            "commit", "--no-gpg-sign", "-m", text)

    def test_update_and_repeat(self):
        self.assertIn("Up to date", update(self.local))
        self.assertEqual(git(self.local, "rev-parse", "HEAD"), git(self.remote, "rev-parse", "HEAD"))
        self.assertIn("Up to date", update(self.local))

    def test_preserve_local_changes(self):
        (self.local / "sample").write_text("edited")
        self.assertIn("local changes", update(self.local))
        self.assertEqual((self.local / "sample").read_text(), "edited")

    def test_do_not_merge_diverged_history(self):
        self.commit(self.local, "local")
        self.assertIn("Update skipped", update(self.local))
        self.assertEqual((self.local / "sample").read_text(), "local")

    def test_offline(self):
        git(self.local, "remote", "set-url", "origin", str(self.remote / "missing"))
        self.assertIn("Using local version", update(self.local))
        self.assertEqual((self.local / "sample").read_text(), "first")
