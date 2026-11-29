"""Discord client foundation with shared configuration and message archival."""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import discord
from discord.ext import commands

log = logging.getLogger("paradoxplus")

INTENTS = discord.Intents.none()
INTENTS.guilds = True
INTENTS.members = True
INTENTS.moderation = True
INTENTS.messages = True
INTENTS.message_content = True
INTENTS.reactions = True
INTENTS.voice_states = True


class ParadoxPlusBot(commands.Bot):
    def __init__(self, store: Any, data_dir: str, owner_id: int) -> None:
        self.store = store
        self.data_dir = Path(data_dir)
        self.owner_id = owner_id
        self.database: dict[str, Any] = {"guilds": {}}
        self._save_lock = asyncio.Lock()
        super().__init__(command_prefix=self._prefix_for, intents=INTENTS, help_command=None, owner_id=owner_id)

    async def _prefix_for(self, bot: commands.Bot, message: discord.Message) -> str:
        if message.guild:
            config = self.database.get("guilds", {}).get(str(message.guild.id), {})
            prefix = config.get("prefix") if isinstance(config, dict) else None
            if isinstance(prefix, str) and prefix:
                return prefix
        return "."

    async def load_database(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        local_state: dict[str, Any] = {"guilds": {}}
        path = self.data_dir / "guild-config.json"
        try:
            parsed = json.loads(path.read_text("utf-8"))
            if isinstance(parsed, dict) and isinstance(parsed.get("guilds"), dict):
                local_state = parsed
        except FileNotFoundError:
            pass
        shared = await self.store.load_state("guild-config")
        if isinstance(shared, dict) and isinstance(shared.get("guilds"), dict):
            self.database = shared
            log.info("Loaded shared guild configuration from PostgreSQL.")
        else:
            self.database = local_state
            await self.store.save_state("guild-config", self.database)
            log.info("Seeded shared guild configuration from local cache.")
        await self._write_local_cache()

    async def _write_local_cache(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        path = self.data_dir / "guild-config.json"
        temp = path.with_suffix(".json.tmp")
        temp.write_text(json.dumps(self.database, ensure_ascii=False, indent=2), "utf-8")
        temp.replace(path)

    async def save_database(self) -> None:
        async with self._save_lock:
            await self.store.save_state("guild-config", self.database)
            await self._write_local_cache()

    async def setup_hook(self) -> None:
        await self.load_extension("paradoxplus.cogs.recruitment")
        await self.load_extension("paradoxplus.cogs.ranks")
        await self.load_extension("paradoxplus.cogs.moderation")
        await self.load_extension("paradoxplus.cogs.ai_chat")
        await self.load_extension("paradoxplus.cogs.general")
        await self.load_extension("paradoxplus.cogs.backup")
        await self.load_extension("paradoxplus.cogs.giveaways")
        await self.load_extension("paradoxplus.cogs.antinuke")
        await self.load_extension("paradoxplus.cogs.tickets")
        await self.load_extension("paradoxplus.cogs.member_utils")
        synced = await self.tree.sync()
        log.info("Synced %s application command(s).", len(synced))
        log.info("Python Discord client setup complete; remaining legacy command parity is in progress.")

    async def on_ready(self) -> None:
        log.info("Connected as %s (%s)", self.user, self.user.id if self.user else "unknown")
        log.info("Serving %s guild(s)", len(self.guilds))

    async def on_message(self, message: discord.Message) -> None:
        if not message.guild or message.author.bot:
            return
        try:
            await self.store.archive_message(message, "create")
        except Exception:
            log.exception("Message archive create failed")

        config = self.database.setdefault("guilds", {}).setdefault(str(message.guild.id), {})
        content = message.content.strip().lower()
        protected_owners = {str(self.owner_id), "1546547605742293118"}
        if content in {"?shutdown", "?online"}:
            if str(message.author.id) not in protected_owners:
                await message.channel.send("Only whitelisted owners can control bot availability.")
                return
            if content == "?shutdown":
                if config.get("botOffline"):
                    await message.channel.send("The bot is already in maintenance mode. Use `?online` to restore commands.")
                else:
                    config["botOffline"] = True
                    await self.save_database()
                    await message.channel.send("Command handling has been paused. Use `?online` to restore commands.")
            else:
                if not config.get("botOffline"):
                    await message.channel.send("The bot is already online.")
                else:
                    config["botOffline"] = False
                    await self.save_database()
                    await message.channel.send("Command handling has been restored.")
            return
        if config.get("botOffline"):
            return
        ai_cog = self.get_cog("AIChat")
        if ai_cog is not None:
            await ai_cog.maybe_answer(message)
        await self.process_commands(message)

    async def on_message_edit(self, before: discord.Message, after: discord.Message) -> None:
        if after.guild:
            try:
                await self.store.archive_message(after, "edit")
            except Exception:
                log.exception("Message archive edit failed")

    async def on_message_delete(self, message: discord.Message) -> None:
        if message.guild:
            try:
                await self.store.archive_message(message, "delete")
            except Exception:
                log.exception("Message archive delete failed")

    async def close(self) -> None:
        await super().close()
