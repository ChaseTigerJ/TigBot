# SPDX-License-Identifier: GPL-3.0-only
"""Offline integration checks for startup and Discord safety boundaries."""

import asyncio
from dataclasses import replace
from datetime import datetime, timezone
import io
from pathlib import Path
import runpy
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "TigBot 0_4"
sys.path.insert(0, str(SOURCE))

import discord
import TigBot_main as main
from TigBot_ai import AIRequestError
from TigBot_config import Settings


def context(*, guild_id=101, can_manage=True, bot_can_manage=True):
    author = SimpleNamespace(guild_permissions=SimpleNamespace(administrator=True))
    me = object()
    user_permissions = SimpleNamespace(manage_messages=can_manage)
    bot_permissions = SimpleNamespace(
        manage_messages=bot_can_manage, view_channel=True, read_message_history=True
    )
    channel = SimpleNamespace(
        permissions_for=Mock(
            side_effect=lambda member: user_permissions if member is author else bot_permissions
        ),
        purge=AsyncMock(return_value=[object(), object()]),
    )
    return SimpleNamespace(
        guild=SimpleNamespace(id=guild_id, me=me) if guild_id else None,
        author=author,
        channel=channel,
        respond=AsyncMock(),
        defer=AsyncMock(),
        interaction=SimpleNamespace(created_at=datetime.now(timezone.utc)),
        bot_permissions=bot_permissions,
    )


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data_dir = Path(self.temp.name) / "runtime-not-created"
        self.settings = Settings(
            discord_token="synthetic-discord-token", guild_ids=(101,), data_dir=self.data_dir
        )

    def test_importing_both_entry_modules_has_no_startup_or_storage_effects(self):
        with (
            patch.object(discord.Bot, "run") as run,
            patch("sqlite3.connect") as connect,
            patch("dotenv.load_dotenv") as dotenv,
            patch("socket.create_connection") as network,
        ):
            runpy.run_path(str(SOURCE / "TigBot_main.py"), run_name="import_check")
            runpy.run_path(str(SOURCE / "TigBot_run.py"), run_name="import_check")
        run.assert_not_called()
        connect.assert_not_called()
        dotenv.assert_not_called()
        network.assert_not_called()
        self.assertFalse(self.data_dir.exists())

    def test_run_wrapper_calls_main_once(self):
        with patch.object(main, "run", return_value=0) as run:
            with self.assertRaises(SystemExit) as exit_result:
                runpy.run_path(str(SOURCE / "TigBot_run.py"), run_name="__main__")
        self.assertEqual(exit_result.exception.code, 0)
        run.assert_called_once_with()

    def test_configuration_check_does_not_create_storage_or_connect(self):
        with (
            patch.object(main, "load_dotenv"),
            patch.object(main, "load_settings", return_value=self.settings),
            patch.object(main, "Storage") as storage,
            patch.object(main, "create_bot") as create_bot,
            patch("sys.stdout", new_callable=io.StringIO),
        ):
            self.assertEqual(main.run(["--check-config"]), 0)
        storage.assert_not_called()
        create_bot.assert_not_called()
        self.assertFalse(self.data_dir.exists())

    def test_missing_token_or_guild_fails_before_storage_and_login(self):
        for settings in [replace(self.settings, discord_token=""), replace(self.settings, guild_ids=())]:
            with (
                self.subTest(has_token=bool(settings.discord_token), has_guild=bool(settings.guild_ids)),
                patch.object(main, "load_dotenv"),
                patch.object(main, "load_settings", return_value=settings),
                patch.object(main, "Storage") as storage,
                patch.object(main, "create_bot") as create_bot,
                self.assertLogs("tigbot", level="ERROR"),
            ):
                self.assertEqual(main.run([]), 2)
                storage.assert_not_called()
                create_bot.assert_not_called()

    def test_valid_run_initializes_storage_and_runs_exactly_once(self):
        store = Mock()
        bot = Mock()
        events = Mock()
        events.attach_mock(store.initialize, "initialize")
        events.attach_mock(bot.run, "run")
        with (
            patch.object(main, "load_dotenv"),
            patch.object(main, "load_settings", return_value=self.settings),
            patch.object(main, "Storage", return_value=store),
            patch.object(main, "create_bot", return_value=bot),
        ):
            self.assertEqual(main.run([]), 0)
        self.assertEqual([call[0] for call in events.mock_calls], ["initialize", "run"])
        bot.run.assert_called_once_with("synthetic-discord-token")

    def test_login_failure_has_nonzero_exit_without_exception_details(self):
        bot = Mock()
        bot.run.side_effect = discord.LoginFailure("synthetic-secret-detail")
        with (
            patch.object(main, "load_dotenv"),
            patch.object(main, "load_settings", return_value=self.settings),
            patch.object(main, "Storage"),
            patch.object(main, "create_bot", return_value=bot),
            self.assertLogs("tigbot", level="ERROR") as logs,
        ):
            self.assertEqual(main.run([]), 1)
        self.assertNotIn("synthetic-secret-detail", " ".join(logs.output))

    def test_privileged_intents_and_optional_event_streams_are_off_by_default(self):
        intents = main.build_intents(self.settings)
        self.assertTrue(intents.guilds)
        for flag in ("members", "presences", "message_content", "voice_states", "guild_messages", "dm_messages"):
            self.assertFalse(getattr(intents, flag), flag)

    def test_ai_and_voice_enable_only_required_intents(self):
        intents = main.build_intents(replace(
            self.settings, ai_enabled=True, message_content=True, vc_creation_id=202
        ))
        self.assertTrue(intents.message_content)
        self.assertTrue(intents.guild_messages)
        self.assertTrue(intents.voice_states)
        self.assertFalse(intents.members)
        self.assertFalse(intents.presences)
        self.assertFalse(intents.dm_messages)
        self.assertFalse(main.build_intents(replace(self.settings, message_content=True)).message_content)


class ModerationTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.settings = Settings(guild_ids=(101,), moderation_enabled=True)

    async def test_default_call_does_not_delete(self):
        ctx = context()
        await main.handle_purge(ctx, self.settings)
        ctx.channel.purge.assert_not_awaited()
        ctx.defer.assert_not_awaited()
        self.assertTrue(ctx.respond.call_args.kwargs["ephemeral"])

    async def test_moderation_disabled_prevents_confirmed_deletion(self):
        ctx = context()
        await main.handle_purge(ctx, replace(self.settings, moderation_enabled=False), 10, True)
        ctx.channel.purge.assert_not_awaited()

    async def test_dm_and_unconfigured_guild_cannot_delete(self):
        for guild_id in (None, 999):
            with self.subTest(guild_id=guild_id):
                ctx = context(guild_id=guild_id)
                await main.handle_purge(ctx, self.settings, 10, True)
                ctx.channel.purge.assert_not_awaited()
                ctx.channel.permissions_for.assert_not_called()

    async def test_amount_and_confirmation_are_checked_at_runtime(self):
        for amount, confirm in [(0, True), (-1, True), (101, True), (1_000_000, True), (True, True), ("10", True), (10, 1), (10, "true")]:
            with self.subTest(amount=amount, confirm=confirm):
                ctx = context()
                await main.handle_purge(ctx, self.settings, amount, confirm)
                ctx.channel.purge.assert_not_awaited()

    async def test_author_and_bot_channel_permissions_are_required(self):
        ctx = context(can_manage=False)
        await main.handle_purge(ctx, self.settings, 10, True)
        ctx.channel.purge.assert_not_awaited()
        for permission in ("manage_messages", "read_message_history", "view_channel"):
            with self.subTest(permission=permission):
                ctx = context()
                setattr(ctx.bot_permissions, permission, False)
                await main.handle_purge(ctx, self.settings, 10, True)
                ctx.channel.purge.assert_not_awaited()

    async def test_confirmed_purge_defers_preserves_pins_and_reports_actual_count(self):
        ctx = context()
        order = []
        ctx.defer.side_effect = lambda **kwargs: order.append("defer")

        async def delete(**kwargs):
            order.append("delete")
            self.assertEqual(kwargs["limit"], 100)
            self.assertEqual(kwargs["before"], ctx.interaction.created_at)
            self.assertFalse(kwargs["check"](SimpleNamespace(pinned=True)))
            self.assertTrue(kwargs["check"](SimpleNamespace(pinned=False)))
            return [object(), object()]

        ctx.channel.purge.side_effect = delete
        await main.handle_purge(ctx, self.settings, 100, True)
        self.assertEqual(order, ["defer", "delete"])
        self.assertIn("Deleted 2 messages", ctx.respond.call_args.args[0])
        self.assertTrue(ctx.respond.call_args.kwargs["ephemeral"])

    async def test_discord_failure_reports_possible_partial_deletion(self):
        ctx = context()
        ctx.channel.purge.side_effect = discord.HTTPException(
            SimpleNamespace(status=500, reason="Server error"), "synthetic-private-detail"
        )
        await main.handle_purge(ctx, self.settings, 10, True)
        reply = ctx.respond.call_args.args[0]
        self.assertIn("Some messages may already have been deleted", reply)
        self.assertNotIn("synthetic-private-detail", reply)


class BotEventTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.settings = Settings(
            guild_ids=(101,), ai_enabled=True, message_content=True,
            ai_channel_ids=(202,), openai_api_key="synthetic-ai-key",
        )
        self.store = Mock()
        self.service = SimpleNamespace(respond=AsyncMock(return_value="AI reply"), close=AsyncMock())
        self.bot = main.create_bot(self.settings, storage=self.store, ai=self.service)
        self.bot._connection.user = SimpleNamespace(id=303)
        self.addAsyncCleanup(self.bot.close)

    def message(self):
        typing_context = MagicMock()
        typing_context.__aenter__ = AsyncMock()
        typing_context.__aexit__ = AsyncMock(return_value=False)
        return SimpleNamespace(
            author=SimpleNamespace(bot=False),
            guild=SimpleNamespace(id=101),
            channel=SimpleNamespace(id=202, typing=Mock(return_value=typing_context), history=Mock()),
            mentions=[SimpleNamespace(id=303)],
            content="<@303> Hello there",
            reply=AsyncMock(),
        )

    async def test_command_registration_scopes_all_commands_and_disables_mentions(self):
        commands = {command.name: command for command in self.bot.pending_application_commands}
        self.assertEqual(set(commands), {"botinfo", "avatar", "randjoke", "purge", "util"})
        for command in commands.values():
            self.assertEqual(command.guild_ids, [101])
        options = {option.name: option for option in commands["purge"].options}
        self.assertEqual(options["amount"].min_value, 1)
        self.assertEqual(options["amount"].max_value, 100)
        self.assertTrue(commands["purge"].default_member_permissions.manage_messages)
        self.assertEqual(self.bot.allowed_mentions.to_dict()["parse"], [])
        self.store.initialize.assert_not_called()

    async def test_ai_ignores_bots_dms_other_guilds_channels_and_unmentioned_messages(self):
        mutations = [
            lambda msg: setattr(msg.author, "bot", True),
            lambda msg: setattr(msg, "guild", None),
            lambda msg: setattr(msg.guild, "id", 999),
            lambda msg: setattr(msg.channel, "id", 999),
            lambda msg: setattr(msg, "mentions", []),
        ]
        for mutate in mutations:
            message = self.message()
            mutate(message)
            await self.bot.on_message(message)
            message.reply.assert_not_awaited()
            message.channel.typing.assert_not_called()
        self.service.respond.assert_not_awaited()

    async def test_ai_sends_only_deliberate_prompt_without_history_or_mentions(self):
        message = self.message()
        await self.bot.on_message(message)
        self.service.respond.assert_awaited_once_with("Hello there")
        message.channel.history.assert_not_called()
        self.assertEqual(self.store.mock_calls, [])
        self.assertEqual(message.reply.call_args.args, ("AI reply",))
        self.assertFalse(message.reply.call_args.kwargs["mention_author"])
        self.assertEqual(message.reply.call_args.kwargs["allowed_mentions"].to_dict()["parse"], [])
        message.channel.typing.return_value.__aexit__.assert_awaited_once()

    async def test_ai_cooldown_discards_repeated_requests(self):
        clock = Mock(monotonic=Mock(return_value=100.0))
        with patch.object(main, "time", clock):
            await self.bot.on_message(self.message())
            await self.bot.on_message(self.message())
            self.service.respond.assert_awaited_once()
            clock.monotonic.return_value = 111.0
            await self.bot.on_message(self.message())
        self.assertEqual(self.service.respond.await_count, 2)

    async def test_ai_does_not_queue_while_another_request_is_active(self):
        async with self.bot.ai_lock:
            await self.bot.on_message(self.message())
        self.service.respond.assert_not_awaited()

    async def test_ai_error_is_generic_and_typing_context_is_cleaned_up(self):
        self.service.respond.side_effect = AIRequestError("synthetic-private-detail")
        message = self.message()
        await self.bot.on_message(message)
        self.assertNotIn("synthetic-private-detail", message.reply.call_args.args[0])
        message.channel.typing.return_value.__aexit__.assert_awaited_once()
        self.assertFalse(self.bot.ai_lock.locked())

    async def test_ai_disabled_does_not_respond_even_when_mentioned(self):
        bot = main.create_bot(replace(self.settings, ai_enabled=False), storage=self.store, ai=self.service)
        self.addAsyncCleanup(bot.close)
        await bot.on_message(self.message())
        self.service.respond.assert_not_awaited()

    async def test_bot_closes_discord_even_if_ai_cleanup_fails(self):
        service = SimpleNamespace(close=AsyncMock(side_effect=AIRequestError("cleanup failed")))
        bot = main.create_bot(self.settings, storage=self.store, ai=service)
        with patch.object(discord.Bot, "close", new_callable=AsyncMock) as close:
            with self.assertRaises(AIRequestError):
                await bot.close()
            close.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
