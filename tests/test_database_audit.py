"""Privacy and read-only guarantees for the offline audit tool."""

import importlib.util
import io
import json
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
import sqlite3
import tempfile
import unittest


SPEC = importlib.util.spec_from_file_location(
    "database_audit", Path(__file__).resolve().parents[1] / "scripts" / "audit_database.py"
)
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


class DatabaseAuditTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "sample.db"

    def create_database(self):
        connection = sqlite3.connect(self.path)
        connection.execute("CREATE TABLE ai_logs(username TEXT, ai_response TEXT)")
        connection.execute("INSERT INTO ai_logs VALUES (?, ?)", ("private-user-canary", "secret-body-canary"))
        connection.commit()
        connection.close()

    def test_counts_without_values_or_writes(self):
        self.create_database()
        before = self.path.read_bytes()
        report = audit.audit_database(self.path)
        self.assertEqual(report["tables"], [{"table": "ai_logs", "columns": ["username", "ai_response"], "rows": 1}])
        encoded = json.dumps(report)
        self.assertNotIn("private-user-canary", encoded)
        self.assertNotIn("secret-body-canary", encoded)
        self.assertEqual(before, self.path.read_bytes())
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_missing_file_is_not_created(self):
        with self.assertRaises(audit.AuditError):
            audit.audit_database(self.path)
        self.assertFalse(self.path.exists())

    def test_existing_sidecar_is_refused(self):
        self.create_database()
        Path(str(self.path) + "-wal").write_bytes(b"private-wal-canary")
        with self.assertRaisesRegex(audit.AuditError, "sidecars exist"):
            audit.audit_database(self.path)

    def test_failure_does_not_print_file_contents_or_path(self):
        self.path.write_bytes(b"secret-file-content-canary")
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(audit.main([str(self.path)]), 1)
        self.assertEqual(stdout.getvalue(), "")
        self.assertNotIn("secret-file-content-canary", stderr.getvalue())
        self.assertNotIn(str(self.path), stderr.getvalue())

    def test_quoted_schema_identifiers(self):
        connection = sqlite3.connect(self.path)
        connection.execute('CREATE TABLE "odd""table"("odd""column" TEXT)')
        connection.commit()
        connection.close()
        report = audit.audit_database(self.path)
        self.assertEqual(report["tables"], [{"table": 'odd"table', "columns": ['odd"column'], "rows": 0}])


if __name__ == "__main__":
    unittest.main()
