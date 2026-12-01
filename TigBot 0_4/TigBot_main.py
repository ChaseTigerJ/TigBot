"""TigBot, originally programmed by Blk-S-Bellamy (ßlk-S-Bellamy).

2.0 modernization in ChaseTigerJ/TigBot: safe startup, configuration, state,
moderation and async optional AI. SPDX-License-Identifier: GPL-3.0-only
"""
import argparse
import asyncio
import logging
import sqlite3
import time

import discord
from dotenv import load_dotenv

from TigBot_ai import AIError, AIService
from TigBot_config import ConfigurationError, REPOSITORY, Settings, load_settings
from TigBot_storage import Storage, read_joke

VERSION = "TigBot 2.0-dev"
program_info = (
    f"{VERSION}\nOriginal developer: Blk-S-Bellamy (ßlk-S-Bellamy)\n"
    "https://github.com/Blk-S-Bellamy/TigBot\n"
    "Modernization: https://github.com/ChaseTigerJ/TigBot\nGNU GPL version 3"
)
LOG = logging.getLogger("tigbot")


def build_intents(settings):
    intents = discord.Intents.none()
    intents.guilds = True
    intents.voice_states = bool(settings.vc_creation_id)
    intents.guild_messages = settings.ai_enabled
    intents.message_content = settings.ai_enabled and settings.message_content
    return intents


class TigBot(discord.Bot):
    def __init__(self, settings, storage, ai):
        super().__init__(intents=build_intents(settings),
                         allowed_mentions=discord.AllowedMentions.none(),
                         debug_guilds=list(settings.guild_ids))
        self.settings = settings
        self.storage = storage
        self.ai = ai
        self.voice_lock = asyncio.Lock()
        self.ai_lock = asyncio.Lock()
        self.next_ai_at = 0.0
        self.startup_complete = False

    async def close(self):
        try:
            await self.ai.close()
        finally:
            await super().close()


async def handle_purge(ctx, settings, amount=10, confirm=False):
    """Authorization and limits are enforced locally, not just in Discord's UI."""
    if ctx.guild is None or ctx.guild.id not in settings.guild_ids:
        await ctx.respond("This command is only available in configured servers.", ephemeral=True)
        return
    if not settings.moderation_enabled:
        await ctx.respond("Moderation is disabled in this installation.", ephemeral=True)
        return
    if type(amount) is not int or not 1 <= amount <= 100 or confirm is not True:
        await ctx.respond("Choose 1–100 messages and set confirm to true. Pinned messages are kept.", ephemeral=True)
        return
    author_permissions = ctx.channel.permissions_for(ctx.author)
    bot_permissions = ctx.channel.permissions_for(ctx.guild.me)
    if not author_permissions.manage_messages:
        await ctx.respond("You need Manage Messages in this channel.", ephemeral=True)
        return
    if not (bot_permissions.manage_messages and bot_permissions.read_message_history and bot_permissions.view_channel):
        await ctx.respond("I need View Channel, Read Message History and Manage Messages here.", ephemeral=True)
        return
    if not hasattr(ctx.channel, "purge"):
        await ctx.respond("This channel does not support message cleanup.", ephemeral=True)
        return
    await ctx.defer(ephemeral=True)
    try:
        deleted = await ctx.channel.purge(
            limit=amount, before=ctx.interaction.created_at,
            check=lambda message: not message.pinned,
            reason="TigBot confirmed moderator cleanup",
        )
    except discord.HTTPException:
        await ctx.respond("Cleanup could not finish. Some messages may already have been deleted.", ephemeral=True)
        return
    await ctx.respond(f"Deleted {len(deleted)} messages; pinned messages were kept.", ephemeral=True)


def create_bot(settings: Settings, *, storage=None, ai=None):
    settings.validate()
    store = storage if storage is not None else Storage(settings.data_dir)
    service = ai if ai is not None else AIService(settings.ai_enabled, settings.openai_api_key, settings.openai_model)
    bot = TigBot(settings, store, service)
    guilds = list(settings.guild_ids)

    async def scope(ctx):
        if ctx.guild is not None and ctx.guild.id in settings.guild_ids:
            return True
        await ctx.respond("This command is only available in configured servers.", ephemeral=True)
        return False

    async def delete_empty_voice(guild, channel_id):
        channel = guild.get_channel(channel_id)
        # Missing cache entries are not evidence that a channel was deleted.
        if not isinstance(channel, discord.VoiceChannel):
            return
        if channel.id == settings.vc_creation_id or channel.category_id != settings.vc_category_id:
            return
        # Without the privileged members intent, the member cache can be empty
        # while people are connected. Voice states are authoritative here.
        if not channel.voice_states:
            await channel.delete(reason="TigBot empty generated voice channel")
            await asyncio.to_thread(store.remove_voice, guild.id, channel.id)

    @bot.event
    async def on_ready():
        async with bot.voice_lock:
            if bot.startup_complete:
                return
            LOG.info("Bot connected.")
            if settings.voice_cleanup_on_startup and settings.vc_creation_id:
                for guild_id in settings.guild_ids:
                    guild = bot.get_guild(guild_id)
                    if guild is None or guild.unavailable:
                        continue
                    for channel_id in await asyncio.to_thread(store.voices, guild_id):
                        try:
                            await delete_empty_voice(guild, channel_id)
                        except discord.HTTPException:
                            LOG.warning("Startup voice cleanup failed; retained channel state.")
            bot.startup_complete = True

    @bot.slash_command(guild_ids=guilds, name="botinfo", description="Show TigBot version and credits")
    async def botinfo(ctx):
        if await scope(ctx):
            await ctx.respond(program_info, ephemeral=True)

    @bot.slash_command(guild_ids=guilds, name="avatar", description="Show a member's avatar")
    async def avatar(ctx, member: discord.Member = None):
        if await scope(ctx):
            await ctx.respond(str((member or ctx.author).display_avatar.url))

    @bot.slash_command(guild_ids=guilds, name="randjoke", description="Read a joke from the optional local collection")
    async def randjoke(ctx):
        if not await scope(ctx):
            return
        await ctx.defer()
        try:
            joke = await asyncio.to_thread(read_joke, settings.joke_database)
        except (sqlite3.Error, OSError):
            joke = None
        await ctx.respond(joke or "The optional joke collection is not configured or is unavailable.")

    @bot.slash_command(guild_ids=guilds, name="purge", description="Delete up to 100 messages after explicit confirmation")
    @discord.default_permissions(manage_messages=True)
    async def purge(ctx, amount: discord.Option(int, min_value=1, max_value=100) = 10, confirm: bool = False):
        await handle_purge(ctx, settings, amount, confirm)

    @bot.slash_command(guild_ids=guilds, name="util", description="View bot diagnostics or refresh its status")
    @discord.default_permissions(administrator=True)
    async def util(ctx, action: discord.Option(str, choices=["database_size", "last_startup", "refresh_status"])):
        if not await scope(ctx):
            return
        if not ctx.author.guild_permissions.administrator:
            await ctx.respond("You need Administrator to use diagnostics.", ephemeral=True)
            return
        if action == "database_size":
            size = store.path.stat().st_size if store.path.exists() else 0
            await ctx.respond(f"Runtime database: {size:,} bytes.", ephemeral=True)
        elif action == "last_startup":
            await ctx.respond(f"Last startup (UTC): {await asyncio.to_thread(store.last_startup)}", ephemeral=True)
        else:
            await bot.change_presence(activity=discord.Activity(type=discord.ActivityType.watching, name="over the server"))
            await ctx.respond("Status refreshed. Configuration changes take effect after restart.", ephemeral=True)

    @bot.event
    async def on_voice_state_update(member, before, after):
        if member.bot or member.guild.id not in settings.guild_ids or not settings.vc_creation_id:
            return
        if before.channel == after.channel:
            return
        async with bot.voice_lock:
            guild = member.guild
            if after.channel is not None and after.channel.id == settings.vc_creation_id:
                def still_in_creator():
                    return (member.voice is not None and member.voice.channel is not None
                            and member.voice.channel.id == settings.vc_creation_id)

                # Events can wait behind another channel operation. Never move
                # someone back after they have already left the creator.
                if not still_in_creator():
                    return
                category = guild.get_channel(settings.vc_category_id)
                if not isinstance(category, discord.CategoryChannel):
                    LOG.warning("Voice category unavailable; creation skipped.")
                    return
                channel = await guild.create_voice_channel(
                    f"🔊・{member.display_name}'s VC"[:100], category=category,
                    reason="TigBot requested temporary voice channel",
                )
                try:
                    await asyncio.to_thread(store.add_voice, guild.id, channel.id)
                    if not still_in_creator():
                        if not channel.voice_states:
                            await channel.delete(reason="TigBot stale voice request rollback")
                            await asyncio.to_thread(store.remove_voice, guild.id, channel.id)
                        return
                    await member.move_to(channel)
                except (discord.HTTPException, sqlite3.Error, OSError):
                    if not channel.voice_states:
                        await channel.delete(reason="TigBot voice creation rollback")
                        await asyncio.to_thread(store.remove_voice, guild.id, channel.id)
                    LOG.warning("Voice move failed; any occupied channel was retained.")
                    return
            if before.channel is not None:
                if before.channel.id in await asyncio.to_thread(store.voices, guild.id):
                    await delete_empty_voice(guild, before.channel.id)

    @bot.event
    async def on_message(message):
        if not settings.ai_enabled or message.author.bot or message.guild is None:
            return
        if message.guild.id not in settings.guild_ids or message.channel.id not in settings.ai_channel_ids:
            return
        if bot.user is None or not any(user.id == bot.user.id for user in message.mentions):
            return
        if bot.ai_lock.locked() or time.monotonic() < bot.next_ai_at:
            return
        prompt = message.content.replace(f"<@{bot.user.id}>", "").replace(f"<@!{bot.user.id}>", "").strip()
        async with bot.ai_lock:
            bot.next_ai_at = time.monotonic() + 10
            try:
                async with message.channel.typing():
                    reply = await service.respond(prompt)
            except AIError:
                reply = "AI is unavailable or the prompt is invalid. Try a message of 1–4000 characters later."
            await message.reply(reply, allowed_mentions=discord.AllowedMentions.none(), mention_author=False)

    @bot.event
    async def on_application_command_error(ctx, error):
        # SDK exceptions can contain message bodies/tokens: never log their text.
        LOG.error("A command failed.")
        await ctx.respond("That command could not finish. Please try again later.", ephemeral=True)

    @bot.event
    async def on_error(event, *args, **kwargs):
        LOG.error("A bot event failed; no event content was logged.")

    return bot


def run(argv=None):
    parser = argparse.ArgumentParser(description="TigBot 2.0 development bot")
    parser.add_argument("--check-config", action="store_true", help="Validate configuration without connecting or creating a database")
    args = parser.parse_args(argv)
    load_dotenv(REPOSITORY / ".env", override=False)
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s: %(message)s")
    LOG.setLevel(logging.INFO)
    # Never emit dependency exception/request details (which can include content).
    for name in ("discord", "openai", "httpx", "httpcore"):
        logger = logging.getLogger(name)
        logger.handlers = [logging.NullHandler()]
        logger.propagate = False
    try:
        settings = load_settings()
        settings.validate(require_token=True)
        if args.check_config:
            print("Configuration valid. No connection or database write performed.")
            return 0
        store = Storage(settings.data_dir)
        store.initialize()
        bot = create_bot(settings, storage=store)
        bot.run(settings.discord_token)
    except ConfigurationError as error:
        LOG.error("%s", error)
        return 2
    except (discord.LoginFailure, discord.PrivilegedIntentsRequired):
        LOG.error("Discord authentication or intent configuration failed.")
        return 1
    except Exception:
        LOG.error("Startup or runtime failed; check configuration, storage permissions and connectivity.")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
