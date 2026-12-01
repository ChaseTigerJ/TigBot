# SPDX-License-Identifier: GPL-3.0-only
"""Offline configuration and persistence contracts, using synthetic data only."""

import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest

REPOSITORY = Path(__file__).resolve().parents[1]
RUNTIME = REPOSITORY / "TigBot 0_4"
sys.path.insert(0, str(RUNTIME))

from TigBot_config import ConfigurationError, load_settings
from TigBot_storage import Storage, read_joke


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.env = {"TIGBOT_DATA_DIR": str(self.root / "state")}

    def test_defaults_disable_privileged_or_destructive_features(self):
        settings = load_settings(self.env)
        self.assertFalse(settings.moderation_enabled)
        self.assertFalse(settings.ai_enabled)
        self.assertFalse(settings.message_content)
        self.assertFalse(settings.voice_cleanup_on_startup)
        self.assertEqual(settings.guild_ids, ())
        self.assertEqual(settings.ai_channel_ids, ())
        self.assertEqual(settings.vc_creation_id, 0)
        self.assertEqual(settings.vc_category_id, 0)
        self.assertIsNone(settings.joke_database)
        self.assertFalse(settings.data_dir.exists())

    def test_credentials_are_optional_until_connecting_and_hidden_in_repr(self):
        settings = load_settings(self.env)
        settings.validate()
        with self.assertRaisesRegex(ConfigurationError, "DISCORD_TOKEN is required"):
            settings.validate(require_token=True)
        settings = load_settings({**self.env, "DISCORD_TOKEN": "synthetic-discord-secret", "OPENAI_API_KEY": "synthetic-ai-secret"})
        self.assertNotIn("synthetic-discord-secret", repr(settings))
        self.assertNotIn("synthetic-ai-secret", repr(settings))
        with self.assertRaisesRegex(ConfigurationError, "test server"):
            settings.validate(require_token=True)

    def test_test_server_allowlist_required_for_connecting(self):
        settings = load_settings({**self.env, "DISCORD_TOKEN": "synthetic-token", "TIGBOT_GUILD_IDS": "101"})
        settings.validate(require_token=True)
        self.assertEqual(settings.guild_ids, (101,))

    def test_ids_parse_deduplicate_and_trim(self):
        settings = load_settings({**self.env, "TIGBOT_GUILD_IDS": "101, 202,101,", "TIGBOT_AI_CHANNEL_IDS": " 303 ,404 ", "TIGBOT_VC_CREATION_ID": "505", "TIGBOT_VC_CATEGORY_ID": "606"})
        self.assertEqual(settings.guild_ids, (101, 202))
        self.assertEqual(settings.ai_channel_ids, (303, 404))
        self.assertEqual((settings.vc_creation_id, settings.vc_category_id), (505, 606))

    def test_invalid_ids_are_rejected_without_echoing_input(self):
        for name in ("TIGBOT_GUILD_IDS", "TIGBOT_AI_CHANNEL_IDS", "TIGBOT_VC_CREATION_ID", "TIGBOT_VC_CATEGORY_ID"):
            for value in ("-1", str(2**63), "synthetic-private-input", "1.5"):
                with self.subTest(name=name, value_type="invalid"):
                    with self.assertRaises(ConfigurationError) as caught:
                        load_settings({**self.env, name: value})
                    self.assertNotIn(value, str(caught.exception))
        with self.assertRaises(ConfigurationError):
            load_settings({**self.env, "TIGBOT_GUILD_IDS": "0"})

    def test_voice_configuration_must_be_paired_and_single_valued(self):
        for values in ({"TIGBOT_VC_CREATION_ID": "101"}, {"TIGBOT_VC_CATEGORY_ID": "202"}, {"TIGBOT_VC_CREATION_ID": "101,202", "TIGBOT_VC_CATEGORY_ID": "303"}):
            with self.subTest(values=tuple(values)):
                with self.assertRaises(ConfigurationError):
                    load_settings({**self.env, **values})

    def test_boolean_settings_reject_ambiguous_values(self):
        for name in ("TIGBOT_MODERATION_ENABLED", "TIGBOT_AI_ENABLED", "TIGBOT_MESSAGE_CONTENT", "TIGBOT_VOICE_CLEANUP_ON_STARTUP"):
            with self.subTest(name=name):
                with self.assertRaises(ConfigurationError) as caught:
                    load_settings({**self.env, name: "synthetic-private-flag"})
                self.assertNotIn("synthetic-private-flag", str(caught.exception))
        self.assertTrue(load_settings({**self.env, "TIGBOT_MODERATION_ENABLED": " TRUE "}).moderation_enabled)

    def test_ai_requires_all_explicit_opt_ins_and_credentials(self):
        enabled = {**self.env, "TIGBOT_AI_ENABLED": "true", "OPENAI_API_KEY": "synthetic-ai-secret", "OPENAI_MODEL": "test-model", "TIGBOT_MESSAGE_CONTENT": "true", "TIGBOT_AI_CHANNEL_IDS": "303"}
        self.assertTrue(load_settings(enabled).ai_enabled)
        for name, value in (("OPENAI_API_KEY", ""), ("OPENAI_MODEL", " "), ("TIGBOT_MESSAGE_CONTENT", "false"), ("TIGBOT_AI_CHANNEL_IDS", "")):
            with self.subTest(missing=name):
                with self.assertRaises(ConfigurationError) as caught:
                    load_settings({**enabled, name: value})
                self.assertNotIn("synthetic-ai-secret", str(caught.exception))

    def test_data_and_joke_paths_must_be_absolute_and_outside_checkout(self):
        for name in ("TIGBOT_DATA_DIR", "TIGBOT_JOKE_DATABASE"):
            for path in ("relative-private-path", str(REPOSITORY), str(REPOSITORY / "private-state")):
                with self.subTest(name=name, path_kind="unsafe"):
                    with self.assertRaises(ConfigurationError) as caught:
                        load_settings({**self.env, name: path})
                    self.assertNotIn(path, str(caught.exception))

    def test_external_symlink_back_into_checkout_is_rejected(self):
        alias = self.root / "checkout-alias"
        alias.symlink_to(REPOSITORY, target_is_directory=True)
        for name in ("TIGBOT_DATA_DIR", "TIGBOT_JOKE_DATABASE"):
            with self.subTest(name=name):
                with self.assertRaises(ConfigurationError):
                    load_settings({**self.env, name: str(alias / "private-state")})

    def test_imports_do_not_touch_sqlite_or_configure_legacy_logging(self):
        code = """
import logging, sqlite3, sys
from unittest.mock import patch
with patch.object(sqlite3, 'connect') as connect, patch.object(logging, 'basicConfig') as logging_config:
    import TigBot_config
    import TigBot_storage
    connect.assert_not_called()
    logging_config.assert_not_called()
    assert 'CNDBL_0_4' not in sys.modules
    assert 'TigBot_logging' not in sys.modules
"""
        result = subprocess.run([sys.executable, "-B", "-c", code], cwd=self.root, env={"PATH": os.defpath, "PYTHONPATH": str(RUNTIME)}, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(list(self.root.iterdir()), [])


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name).resolve()
        self.data_dir = self.root / "state"
        self.storage = Storage(self.data_dir)

    def test_construction_is_side_effect_free(self):
        self.assertFalse(self.data_dir.exists())

    def test_initialization_uses_private_permissions_and_only_operational_tables(self):
        self.storage.initialize()
        self.assertEqual(stat.S_IMODE(self.data_dir.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(self.storage.path.stat().st_mode), 0o600)
        self.assertNotIn(REPOSITORY, self.storage.path.parents)
        connection = sqlite3.connect(self.storage.path)
        try:
            tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
        finally:
            connection.close()
        self.assertEqual(tables, {"generated_vc", "runtime"})
        self.assertNotEqual(self.storage.last_startup(), "Unavailable")

    def test_voice_state_survives_new_storage_instance_and_reinitialization(self):
        self.storage.initialize()
        self.storage.add_voice(101, 1001)
        self.storage.add_voice(202, 2001)
        reopened = Storage(self.data_dir)
        reopened.initialize()
        self.assertEqual(reopened.voices(101), [1001])
        self.assertEqual(reopened.voices(202), [2001])

    def test_reads_and_deletes_are_scoped_to_guild(self):
        self.storage.initialize()
        self.storage.add_voice(101, 1001)
        self.storage.add_voice(202, 2001)
        self.storage.remove_voice(202, 1001)
        self.assertEqual(self.storage.voices(101), [1001])
        self.assertEqual(self.storage.voices(202), [2001])
        self.assertEqual(self.storage.voices(303), [])
        self.storage.remove_voice(101, 1001)
        self.assertEqual(self.storage.voices(101), [])
        self.assertEqual(self.storage.voices(202), [2001])

    def test_database_symlink_is_refused_without_touching_target(self):
        target = self.root / "private-target"
        target.write_bytes(b"synthetic-private-data")
        self.data_dir.mkdir()
        self.storage.path.symlink_to(target)
        original_mode = stat.S_IMODE(target.stat().st_mode)
        with self.assertRaisesRegex(ValueError, "symlink"):
            self.storage.initialize()
        self.assertEqual(target.read_bytes(), b"synthetic-private-data")
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), original_mode)

    def test_existing_database_permissions_are_tightened(self):
        self.storage.initialize()
        self.storage.path.chmod(0o644)
        self.storage.initialize()
        self.assertEqual(stat.S_IMODE(self.storage.path.stat().st_mode), 0o600)

    def test_existing_directory_permissions_are_preserved_but_database_is_private(self):
        self.data_dir.mkdir(mode=0o755)
        self.data_dir.chmod(0o755)
        self.storage.initialize()
        self.assertEqual(stat.S_IMODE(self.data_dir.stat().st_mode), 0o755)
        self.assertEqual(stat.S_IMODE(self.storage.path.stat().st_mode), 0o600)

    def test_missing_joke_collection_does_not_create_database(self):
        path = self.root / "missing-jokes.db"
        self.assertIsNone(read_joke(None))
        self.assertIsNone(read_joke(path))
        self.assertFalse(path.exists())

    def test_empty_reviewed_joke_collection_is_optional(self):
        path = self.root / "empty-jokes.db"
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE jokes(joke TEXT)")
        connection.commit()
        connection.close()
        before = path.read_bytes()
        self.assertIsNone(read_joke(path))
        self.assertEqual(before, path.read_bytes())

    def test_reviewed_jokes_are_read_only_and_fit_a_discord_message(self):
        path = self.root / "reviewed-jokes.db"
        connection = sqlite3.connect(path)
        connection.execute("CREATE TABLE jokes(joke TEXT)")
        connection.execute("INSERT INTO jokes VALUES (?)", ("Synthetic joke " + "x" * 4000,))
        connection.commit()
        connection.close()
        before = path.read_bytes()
        joke = read_joke(path)
        self.assertTrue(joke.startswith("Synthetic joke"))
        self.assertLessEqual(len(joke), 1900)
        self.assertEqual(before, path.read_bytes())


if __name__ == "__main__":
    unittest.main()
