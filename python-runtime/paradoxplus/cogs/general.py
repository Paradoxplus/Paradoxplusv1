"""General utility commands."""
from __future__ import annotations

import discord
from discord.ext import commands


class General(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    @commands.hybrid_command(name="ping", description="Check bot and gateway latency.")
    async def ping(self, ctx: commands.Context) -> None:
        elapsed = 0
        if ctx.message:
            elapsed = max(0, round((discord.utils.utcnow() - ctx.message.created_at).total_seconds() * 1000))
        gateway = round(self.bot.latency * 1000) if self.bot.latency >= 0 else -1
        await ctx.reply(f"🏓 Pong!\n**Bot latency:** {elapsed} ms\n**Gateway latency:** {gateway} ms", mention_author=False)

    @commands.hybrid_command(name="prefix", description="Change this server's command prefix.")
    @commands.guild_only()
    async def prefix(self, ctx: commands.Context, new_prefix: str) -> None:
        if not (ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator
                or (self.bot.owner_id and ctx.author.id == self.bot.owner_id)):
            return await ctx.reply("You need Manage Server or Administrator to change the prefix.", mention_author=False)
        if not 1 <= len(new_prefix) <= 5 or any(char.isspace() for char in new_prefix):
            return await ctx.reply("Prefix must be 1–5 characters with no spaces.", mention_author=False)
        config = self.bot.database.setdefault("guilds", {}).setdefault(str(ctx.guild.id), {})
        config["prefix"] = new_prefix
        await self.bot.save_database()
        await ctx.reply(f"Server prefix changed to `{new_prefix}`.", mention_author=False)

    @commands.hybrid_command(name="help", description="Show the currently migrated commands.")
    async def help(self, ctx: commands.Context) -> None:
        embed = discord.Embed(
            title="Paradoxplus commands",
            description="The Python migration is still in progress. These commands are currently available.",
            colour=discord.Colour.dark_grey(),
        )
        embed.add_field(name="Ranks", value="`promote`, `demote`, `setrank`, `rank-config`", inline=False)
        embed.add_field(name="Recruitment", value="`recruit`, `unrecruit`, `recruits`, `recruitleaderboard`, `recruitstats`", inline=False)
        embed.add_field(name="Moderation", value="`warn`, `warnings`, `unwarn`, `clear-warnings`, `strike`, `strikes`, `remove-strike`, `timeout`, `untimeout`, `mute`, `unmute`, `kick`, `ban`, `purge`", inline=False)
        embed.add_field(name="AI", value="Mention the bot or use an AI-configured channel. Admins can use `ai-config`.", inline=False)
        embed.add_field(name="Utilities", value="`ping`, `prefix`, `help`", inline=False)
        await ctx.reply(embed=embed, mention_author=False)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(General(bot))
