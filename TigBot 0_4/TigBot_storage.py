"""Minimal private state for TigBot 2.0; GPL-3.0-only. See ATTRIBUTION.md.

Never copies/opens the old database or stores conversation/user history.
"""
from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3

from TigBot_config import external_path


class Storage:
    def __init__(self, data_dir: Path):
        self.data_dir = external_path(str(data_dir), "TIGBOT_DATA_DIR")
        self.path = self.data_dir / "tigbot-v2.db"

    def _connect(self):
        return sqlite3.connect(self.path, timeout=5)

    def initialize(self):
        self.data_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        if self.path.is_symlink():
            raise ValueError("The runtime database must not be a symlink.")
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        self.path.chmod(0o600)
        with closing(self._connect()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS generated_vc (guild_id INTEGER NOT NULL, vc_id INTEGER PRIMARY KEY)")
            db.execute("CREATE TABLE IF NOT EXISTS runtime (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("INSERT OR REPLACE INTO runtime VALUES (?, ?)", ("last_startup", datetime.now(timezone.utc).isoformat()))

    def add_voice(self, guild_id, channel_id):
        with closing(self._connect()) as db, db:
            db.execute("INSERT OR REPLACE INTO generated_vc VALUES (?, ?)", (guild_id, channel_id))

    def remove_voice(self, guild_id, channel_id):
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM generated_vc WHERE guild_id=? AND vc_id=?", (guild_id, channel_id))

    def voices(self, guild_id):
        with closing(self._connect()) as db:
            return [row[0] for row in db.execute("SELECT vc_id FROM generated_vc WHERE guild_id=?", (guild_id,))]

    def last_startup(self):
        with closing(self._connect()) as db:
            row = db.execute("SELECT value FROM runtime WHERE key=?", ("last_startup",)).fetchone()
            return row[0] if row else "Unavailable"


def read_joke(path):
    """Read only an explicitly supplied archive. No download or auto-extraction."""
    if path is None or not path.is_file():
        return None
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.execute("PRAGMA query_only=ON")
        row = db.execute("SELECT joke FROM jokes ORDER BY RANDOM() LIMIT 1").fetchone()
        return str(row[0]).replace("#", '"').replace("^", "'")[:1900] if row else None
