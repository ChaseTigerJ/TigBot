#!/usr/bin/env python3
"""Reject private runtime files from Git's index without opening their contents.

GPL-3.0-only; see LICENSE and ATTRIBUTION.md. This is a filename guard, not a
credential scanner or a Git-history audit.
"""
from __future__ import annotations

import json
from pathlib import Path, PurePosixPath
import re
import subprocess


# Inherited asset, excluded from the image and runtime; content is NOT cleared.
LEGACY_ARCHIVE = "TigBot 0_4/jokes.db.7z"
DATABASE = re.compile(r"\.(?:db|sqlite\d*)(?:$|[.-])", re.IGNORECASE)
PRIVATE_KEY = re.compile(r"\.(?:pem|key|p12|pfx|jks|keystore)(?:$|\.)", re.IGNORECASE)
LOG_FILE = re.compile(r"\.log(?:$|\.)", re.IGNORECASE)


def find_violations(paths):
    violations = []
    for path in sorted(paths):
        name = PurePosixPath(path).name
        lower = name.lower()
        if path == LEGACY_ARCHIVE:
            continue
        if lower.startswith(".env") and name != ".env.example":
            category = "environment file"
        elif DATABASE.search(name):
            category = "database, sidecar or database archive"
        elif PRIVATE_KEY.search(name) or lower in {
            "id_rsa", "id_dsa", "id_ecdsa", "id_ed25519", "credentials.json"
        }:
            category = "credential or private-key file"
        elif LOG_FILE.search(name):
            category = "log file"
        else:
            continue
        violations.append((path, category))
    return violations


def main(repository=None):
    root = Path(repository) if repository is not None else Path(__file__).resolve().parents[1]
    try:
        result = subprocess.run(
            ["git", "ls-files", "--cached", "-z"], cwd=root,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        print("Could not inspect the Git index.")
        return 2
    paths = [path.decode("utf-8", errors="surrogateescape")
             for path in result.stdout.split(b"\0") if path]
    violations = find_violations(paths)
    for path, category in violations:
        # JSON escaping prevents control characters in filenames affecting logs.
        print(f"Blocked {category}: {json.dumps(path, ensure_ascii=True)}")
    if violations:
        return 1
    print("Tracked-file guard passed. File contents and Git history were not scanned.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
