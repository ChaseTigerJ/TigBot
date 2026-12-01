#!/usr/bin/env python3
"""Inspect an offline SQLite snapshot without outputting stored row values.

Licensed under GNU GPL version 3; see LICENSE.
No legacy TigBot modules are imported: those imports can mutate the database.
"""

import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import sys


class AuditError(Exception):
    """A safe, fixed-message audit failure."""


def _digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.digest()


def _quote_identifier(name):
    return '"' + name.replace('"', '""') + '"'


def audit_database(path):
    """Return schema names and aggregate counts, never stored values or SQL.

    Only use this on an offline, consistent snapshot. Immutable mode prevents
    journal creation but assumes the file is not changing under the reader.
    Existing journals/WAL files are refused rather than silently omitting data.
    """
    try:
        path = Path(path).resolve(strict=True)
        if not path.is_file():
            raise AuditError("The audit requires an existing regular database file.")
        if any(Path(str(path) + suffix).exists() for suffix in ("-wal", "-shm", "-journal")):
            raise AuditError("Database sidecars exist. Audit a consistent offline backup instead.")
        before = _digest(path)
        with path.open("rb") as stream:
            if stream.read(16) != b"SQLite format 3\x00":
                raise AuditError("The input is not a supported SQLite database.")
        connection = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
        try:
            connection.execute("PRAGMA query_only=ON")
            connection.execute("PRAGMA trusted_schema=OFF")
            # Bound work on unusually large or malformed files.
            steps = 0

            def stop_expensive_query():
                nonlocal steps
                steps += 1
                return int(steps > 100_000)

            connection.set_progress_handler(stop_expensive_query, 1000)
            integrity_ok = connection.execute("PRAGMA quick_check").fetchall() == [("ok",)]
            if not integrity_ok:
                raise AuditError("SQLite integrity checking failed; details are suppressed.")
            report = {
                "bytes": path.stat().st_size,
                "page_count": connection.execute("PRAGMA page_count").fetchone()[0],
                "page_size": connection.execute("PRAGMA page_size").fetchone()[0],
                "freelist_count": connection.execute("PRAGMA freelist_count").fetchone()[0],
                "integrity_ok": True,
                "tables": [],
            }
            tables = connection.execute(
                "SELECT name FROM sqlite_schema "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
            ).fetchall()
            for (name,) in tables:
                quoted = _quote_identifier(name)
                columns = [row[1] for row in connection.execute("PRAGMA table_info(" + quoted + ")")]
                count = connection.execute("SELECT count(*) FROM " + quoted).fetchone()[0]
                report["tables"].append({"table": name, "columns": columns, "rows": count})
        finally:
            connection.close()
        if before != _digest(path):
            raise AuditError("The file changed during the audit; discard this result and use an offline backup.")
        return report
    except (OSError, sqlite3.Error, ValueError):
        # Never echo an exception: malformed files, SQL or paths may carry data.
        raise AuditError("Unable to audit the database safely; details are suppressed.") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Existing, offline SQLite database snapshot")
    args = parser.parse_args(argv)
    try:
        report = audit_database(args.database)
    except AuditError as error:
        print(str(error), file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
