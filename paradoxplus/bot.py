"""Minimal Discord client for the Paradox • Core anti-nuke product."""
from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import Any

import discord
from discord.ext import commands

log = logging.getLogger("paradoxplus")

# Anti-nuke does not need message-content, reactions, or voice access.
INTENTS = discord.Intents.none()
INTENTS.guilds = True
INTENTS.members = True
INTENTS.moderation = True


class ParadoxPlusBot(commands.Bot):
    def __init__(self, store: Any, data_dir: str, owner_id: int) -> None:
        self.store = store
        self.data_dir = Path(data_dir)
        self.owner_id = owner_id
        self.database: dict[str, Any] = {"guilds": {}}
        self._save_lock = asyncio.Lock()
        super().__init__(
            command_prefix=".",
            intents=INTENTS,
            help_command=None,
            owner_id=owner_id,
            description="Paradox • Core — advanced Discord server protection.",
        )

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
            log.info("Loaded shared guild security configuration from PostgreSQL.")
        else:
            self.database = local_state
            await self.store.save_state("guild-config", self.database)
            log.info("Seeded shared guild security configuration from local cache.")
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
        # Deliberately load only defensive server-security functionality.
        await self.load_extension("paradoxplus.cogs.antinuke")
        synced = await self.tree.sync()
        log.info("Paradox • Core synced %s anti-nuke application command(s).", len(synced))
        log.info("Anti-nuke-only runtime loaded; unrelated legacy cogs are disabled.")

    async def on_ready(self) -> None:
        log.info("Paradox • Core connected as %s (%s)", self.user, self.user.id if self.user else "unknown")
        log.info("Protecting %s guild(s)", len(self.guilds))

    async def close(self) -> None:
        await super().close()
