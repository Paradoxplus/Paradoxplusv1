"""Mention/channel-triggered AI chat with configurable OpenAI-compatible provider."""
from __future__ import annotations

import asyncio
import logging
import os
import time
from collections import defaultdict, deque

import aiohttp
import discord
from discord.ext import commands

log = logging.getLogger("paradoxplus.ai")


class AIChat(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot
        self.api_key = os.getenv("AI_API_KEY") or os.getenv("OPENAI_API_KEY", "")
        self.base_url = (os.getenv("AI_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.model = os.getenv("AI_MODEL") or "gpt-4o-mini"
        self._session: aiohttp.ClientSession | None = None
        self._semaphore = asyncio.Semaphore(2)
        self._cooldowns: dict[int, float] = {}
        self._history: dict[int, deque] = defaultdict(lambda: deque(maxlen=12))

    async def cog_load(self) -> None:
        self._session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=35))

    async def cog_unload(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()

    def config(self, guild_id: int) -> dict:
        config = self.bot.database.setdefault("guilds", {}).setdefault(str(guild_id), {})
        if not isinstance(config.get("aiChannelIds"), list):
            config["aiChannelIds"] = []
        return config

    async def maybe_answer(self, message: discord.Message) -> None:
        if not message.guild or message.author.bot or not self.api_key or not self._session:
            return
        config = self.config(message.guild.id)
        mentioned = self.bot.user is not None and self.bot.user in message.mentions
        channel_enabled = str(message.channel.id) in [str(x) for x in config["aiChannelIds"]]
        if not mentioned and not channel_enabled:
            return
        if message.content.startswith(".") or message.content.startswith("?"):
            return
        if not config.get("aiEnabled", True):
            return
        now = time.monotonic()
        if now - self._cooldowns.get(message.author.id, 0) < 4:
            return
        self._cooldowns[message.author.id] = now
        prompt = message.content
        if self.bot.user:
            prompt = prompt.replace(f"<@{self.bot.user.id}>", "").replace(f"<@!{self.bot.user.id}>", "").strip()
        if not prompt:
            prompt = "Hey, what can you help me with?"
        history = self._history[message.channel.id]
        history.append({"role": "user", "content": f"{message.author.display_name}: {prompt[:3000]}"})
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": "You are Paradoxplus, a friendly and concise Discord server assistant. Be helpful, respectful, and do not claim to perform actions you cannot perform."},
                *list(history),
            ],
            "temperature": 0.7,
            "max_tokens": 700,
        }
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        try:
            async with self._semaphore, message.channel.typing():
                async with self._session.post(self.base_url + "/chat/completions", json=payload, headers=headers) as response:
                    if response.status == 429:
                        await message.reply("I'm being rate-limited right now. Please try again shortly.", mention_author=False)
                        return
                    if response.status >= 400:
                        log.warning("AI provider returned HTTP %s", response.status)
                        await message.reply("The AI service is temporarily unavailable.", mention_author=False)
                        return
                    data = await response.json()
            answer = data.get("choices", [{}])[0].get("message", {}).get("content", "")
            if not isinstance(answer, str) or not answer.strip():
                return
            answer = answer.strip()[:1900]
            history.append({"role": "assistant", "content": answer})
            await message.reply(answer, mention_author=False, allowed_mentions=discord.AllowedMentions.none())
        except asyncio.TimeoutError:
            await message.reply("That took too long. Please try again.", mention_author=False)
        except aiohttp.ClientError:
            log.exception("AI provider network error")
            await message.reply("I couldn't reach the AI service just now.", mention_author=False)
        except Exception:
            log.exception("Unexpected AI response error")

    @commands.hybrid_group(name="ai-config", description="Configure AI chat channels.", invoke_without_command=True)
    @commands.guild_only()
    async def ai_config(self, ctx: commands.Context) -> None:
        if not (ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator
                or (self.bot.owner_id and ctx.author.id == self.bot.owner_id)):
            return await ctx.reply("You need Manage Server or Administrator.", mention_author=False)
        config = self.config(ctx.guild.id)
        channels = [f"<#{channel_id}>" for channel_id in config["aiChannelIds"]]
        await ctx.reply("AI is " + ("enabled" if config.get("aiEnabled", True) else "disabled")
                        + "\nChannels: " + (", ".join(channels) if channels else "none")
                        + ("\nProvider key configured." if self.api_key else "\nNo AI_API_KEY / OPENAI_API_KEY is configured."),
                        mention_author=False)

    @ai_config.command(name="add", description="Enable AI replies in a text channel.")
    async def add_channel(self, ctx: commands.Context, channel: discord.TextChannel) -> None:
        if not (ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator
                or (self.bot.owner_id and ctx.author.id == self.bot.owner_id)):
            return await ctx.reply("You need Manage Server or Administrator.", mention_author=False)
        config = self.config(ctx.guild.id)
        if str(channel.id) not in [str(x) for x in config["aiChannelIds"]]:
            config["aiChannelIds"].append(str(channel.id))
        config["aiEnabled"] = True
        await self.bot.save_database()
        await ctx.reply(f"AI replies enabled in {channel.mention}.", mention_author=False)

    @ai_config.command(name="remove", description="Disable AI replies in a text channel.")
    async def remove_channel(self, ctx: commands.Context, channel: discord.TextChannel) -> None:
        if not (ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator
                or (self.bot.owner_id and ctx.author.id == self.bot.owner_id)):
            return await ctx.reply("You need Manage Server or Administrator.", mention_author=False)
        config = self.config(ctx.guild.id)
        config["aiChannelIds"] = [x for x in config["aiChannelIds"] if str(x) != str(channel.id)]
        await self.bot.save_database()
        await ctx.reply(f"AI replies disabled in {channel.mention}.", mention_author=False)

    @ai_config.command(name="enable", description="Enable AI replies when mentioned or in configured channels.")
    async def enable(self, ctx: commands.Context) -> None:
        if not (ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator
                or (self.bot.owner_id and ctx.author.id == self.bot.owner_id)):
            return await ctx.reply("You need Manage Server or Administrator.", mention_author=False)
        self.config(ctx.guild.id)["aiEnabled"] = True
        await self.bot.save_database()
        await ctx.reply("AI chat enabled.", mention_author=False)

    @ai_config.command(name="disable", description="Disable AI replies in this server.")
    async def disable(self, ctx: commands.Context) -> None:
        if not (ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator
                or (self.bot.owner_id and ctx.author.id == self.bot.owner_id)):
            return await ctx.reply("You need Manage Server or Administrator.", mention_author=False)
        self.config(ctx.guild.id)["aiEnabled"] = False
        await self.bot.save_database()
        await ctx.reply("AI chat disabled.", mention_author=False)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AIChat(bot))
