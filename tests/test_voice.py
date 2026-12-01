"""Offline regression tests for safe voice lifecycle without member caching."""
from dataclasses import replace
from pathlib import Path
import sqlite3
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "TigBot 0_4"))
import discord
from TigBot_config import Settings
from TigBot_main import create_bot


class VoiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.settings = Settings(guild_ids=(101,), vc_creation_id=202, vc_category_id=303,
                                 voice_cleanup_on_startup=True)
        self.store = Mock(voices=Mock(return_value=[404]))
        self.ai = SimpleNamespace(close=AsyncMock())
        self.channel = Mock(spec=discord.VoiceChannel)
        self.channel.id = 404
        self.channel.category_id = 303
        self.channel.members = []
        self.channel.voice_states = {}
        self.channel.delete = AsyncMock()
        self.guild = SimpleNamespace(id=101, unavailable=False, get_channel=Mock(return_value=self.channel))
        self.bot = self.make_bot(self.settings)

    def make_bot(self, settings):
        bot = create_bot(settings, storage=self.store, ai=self.ai)
        bot.get_guild = Mock(return_value=self.guild)
        self.addAsyncCleanup(bot.close)
        return bot

    async def test_empty_member_cache_does_not_delete_occupied_channel(self):
        self.channel.voice_states = {505: object()}
        await self.bot.on_ready()
        self.channel.delete.assert_not_awaited()
        self.store.remove_voice.assert_not_called()

    async def test_empty_recorded_channel_deleted_once_across_ready_events(self):
        await self.bot.on_ready()
        await self.bot.on_ready()
        self.channel.delete.assert_awaited_once()
        self.store.remove_voice.assert_called_once_with(101, 404)
        self.store.voices.assert_called_once_with(101)

    async def test_cleanup_remains_opt_in(self):
        bot = self.make_bot(replace(self.settings, voice_cleanup_on_startup=False))
        await bot.on_ready()
        self.store.voices.assert_not_called()
        self.channel.delete.assert_not_awaited()

    async def test_unrelated_category_and_creator_channel_are_preserved(self):
        self.channel.category_id = 999
        await self.bot.on_ready()
        self.channel.delete.assert_not_awaited()
        bot = self.make_bot(self.settings)
        self.channel.category_id = 303
        self.channel.id = 202
        await bot.on_ready()
        self.channel.delete.assert_not_awaited()

    async def test_missing_cache_and_unavailable_guild_preserve_state(self):
        self.guild.get_channel.return_value = None
        await self.bot.on_ready()
        self.store.remove_voice.assert_not_called()
        self.guild.unavailable = True
        self.store.voices.reset_mock()
        bot = self.make_bot(self.settings)
        await bot.on_ready()
        self.store.voices.assert_not_called()

    async def test_storage_failure_can_retry_on_next_ready(self):
        self.store.voices.side_effect = [sqlite3.OperationalError("synthetic error"), [404]]
        with self.assertRaises(sqlite3.Error):
            await self.bot.on_ready()
        self.assertFalse(self.bot.startup_complete)
        await self.bot.on_ready()
        self.channel.delete.assert_awaited_once()

    def creation_event(self):
        category = Mock(spec=discord.CategoryChannel)
        self.guild.get_channel.return_value = category
        self.guild.create_voice_channel = AsyncMock(return_value=self.channel)
        creator = SimpleNamespace(id=202)
        member = SimpleNamespace(bot=False, guild=self.guild, display_name="Synthetic member",
                                 voice=SimpleNamespace(channel=creator), move_to=AsyncMock())
        return member, SimpleNamespace(channel=None), SimpleNamespace(channel=creator)

    async def test_creation_persists_guild_state_before_move(self):
        member, before, after = self.creation_event()
        async def move(channel):
            self.store.add_voice.assert_called_once_with(101, 404)
        member.move_to.side_effect = move
        await self.bot.on_voice_state_update(member, before, after)
        member.move_to.assert_awaited_once_with(self.channel)
        self.channel.delete.assert_not_awaited()

    async def test_stale_join_does_not_create_or_move(self):
        member, before, after = self.creation_event()
        member.voice = None
        await self.bot.on_voice_state_update(member, before, after)
        self.guild.create_voice_channel.assert_not_awaited()
        member.move_to.assert_not_awaited()

    async def test_leave_during_creation_rolls_back_without_moving_member(self):
        member, before, after = self.creation_event()
        async def create(*args, **kwargs):
            member.voice = None
            return self.channel
        self.guild.create_voice_channel.side_effect = create
        await self.bot.on_voice_state_update(member, before, after)
        member.move_to.assert_not_awaited()
        self.channel.delete.assert_awaited_once()
        self.store.remove_voice.assert_called_once_with(101, 404)

    async def test_failed_move_only_rolls_back_empty_channel(self):
        member, before, after = self.creation_event()
        member.move_to.side_effect = discord.HTTPException(SimpleNamespace(status=403, reason="Forbidden"), "test")
        self.channel.voice_states = {505: object()}
        await self.bot.on_voice_state_update(member, before, after)
        self.channel.delete.assert_not_awaited()
        self.store.remove_voice.assert_not_called()

    async def test_leave_only_deletes_recorded_empty_channels(self):
        member, _, _ = self.creation_event()
        self.guild.get_channel.return_value = self.channel
        before, after = SimpleNamespace(channel=self.channel), SimpleNamespace(channel=None)
        await self.bot.on_voice_state_update(member, before, after)
        self.channel.delete.assert_awaited_once()
        self.store.voices.assert_called_once_with(101)

    async def test_bots_and_unconfigured_servers_do_not_create_channels(self):
        member, before, after = self.creation_event()
        member.bot = True
        await self.bot.on_voice_state_update(member, before, after)
        member.bot = False
        member.guild.id = 999
        await self.bot.on_voice_state_update(member, before, after)
        self.guild.create_voice_channel.assert_not_awaited()
        self.store.add_voice.assert_not_called()
