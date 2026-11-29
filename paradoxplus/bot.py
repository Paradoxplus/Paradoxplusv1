"""Discord client foundation. Feature cogs are added in subsequent migration stages."""
from __future__ import annotations

import logging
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
    def __init__(self) -> None:
        super().__init__(command_prefix=".", intents=INTENTS, help_command=None)

    async def setup_hook(self) -> None:
        # Commands and feature extensions are registered by later migration stages.
        log.info("Python Discord client setup complete; feature parity is still in progress.")

    async def on_ready(self) -> None:
        log.info("Connected as %s (%s)", self.user, self.user.id if self.user else "unknown")
        log.info("Serving %s guild(s)", len(self.guilds))
