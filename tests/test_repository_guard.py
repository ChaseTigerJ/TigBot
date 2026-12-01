"""Synthetic checks for repository privacy boundaries; GPL-3.0-only."""
from contextlib import redirect_stdout
import importlib.util
import io
from pathlib import Path
import subprocess
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location(
    "repository_guard", Path(__file__).resolve().parents[1] / "scripts/check_repository.py"
)
guard = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guard)


class RepositoryGuardTests(unittest.TestCase):
    def test_private_paths_including_archives_are_blocked(self):
        paths = [".env", "private/.env.local", "state.db", "state.db-wal",
                 "state.sqlite3-shm", "backup.sqlite.gz", "db.sqlite3.tar.gz",
                 "new/jokes.db.7z", "tls/key.pem", "tls/key.pem.zip",
                 "id_ed25519", "credentials.json", "runtime.log.1"]
        self.assertEqual({p for p, _ in guard.find_violations(paths)}, set(paths))

    def test_source_example_and_exact_inherited_asset_allowed(self):
        paths = [".env.example", "README.md", "requirements.txt",
                 "tests/test_storage.py", guard.LEGACY_ARCHIVE]
        self.assertEqual(guard.find_violations(paths), [])

    def test_git_index_checked_without_reading_or_printing_contents(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", tmp], check=True)
            name = "private\nfile.db"
            secret = "synthetic-private-canary-DO-NOT-PRINT"
            (root / name).write_text(secret)
            subprocess.run(["git", "-C", tmp, "add", "--", name], check=True)
            # Deleting the working copy does not conceal a tracked index entry.
            (root / name).unlink()
            output = io.StringIO()
            with redirect_stdout(output):
                status = guard.main(root)
            self.assertEqual(status, 1)
            self.assertNotIn(secret, output.getvalue())
            self.assertIn(r"private\nfile.db", output.getvalue())
            self.assertEqual(len(output.getvalue().splitlines()), 1)

    def test_not_a_repository_fails_closed_without_raw_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = io.StringIO()
            with redirect_stdout(output):
                status = guard.main(Path(tmp) / "missing")
            self.assertEqual(status, 2)
            self.assertEqual(output.getvalue(), "Could not inspect the Git index.\n")
