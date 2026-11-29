"""Core moderation commands; all records persist in shared guild configuration."""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone

import discord
from discord.ext import commands

log = logging.getLogger("paradoxplus.moderation")


def owner(ctx: commands.Context) -> bool:
    return bool(ctx.bot.owner_id and ctx.author.id == ctx.bot.owner_id)


def can_moderate(ctx: commands.Context) -> bool:
    p = ctx.author.guild_permissions
    return owner(ctx) or p.administrator or p.moderate_members or p.manage_messages


def can_manage_roles(ctx: commands.Context) -> bool:
    p = ctx.author.guild_permissions
    return owner(ctx) or p.administrator or p.manage_roles


def duration_delta(raw: str) -> timedelta | None:
    match = re.fullmatch(r"(\d{1,4})(s|m|h|d)", raw.lower())
    if not match:
        return None
    amount, unit = int(match.group(1)), match.group(2)
    return amount * {"s": timedelta(seconds=1), "m": timedelta(minutes=1),
                     "h": timedelta(hours=1), "d": timedelta(days=1)}[unit]


class Moderation(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    def config(self, guild_id: int) -> dict:
        config = self.bot.database.setdefault("guilds", {}).setdefault(str(guild_id), {})
        for key in ("warnings", "warningHistory", "strikes", "strikeHistory", "moderationCases", "ranks", "history"):
            if not isinstance(config.get(key), list):
                config[key] = []
        return config

    def hierarchy_ok(self, ctx: commands.Context, target: discord.Member) -> bool:
        if target.id == ctx.author.id or target.id == ctx.guild.owner_id:
            return False
        if self.bot.owner_id and target.id == self.bot.owner_id:
            return False
        if not owner(ctx) and target.top_role >= ctx.author.top_role:
            return False
        me = ctx.guild.me
        return bool(me and (target.top_role < me.top_role or target.id == ctx.guild.owner_id))

    async def log_case(self, ctx: commands.Context, action: str, target: discord.Member | None,
                       reason: str, case_id: int) -> None:
        config = self.config(ctx.guild.id)
        channel_id = config.get("logChannelId")
        channel = ctx.guild.get_channel(int(channel_id)) if str(channel_id or "").isdigit() else None
        if isinstance(channel, discord.TextChannel):
            target_text = target.mention if target else "Unknown member"
            embed = discord.Embed(title=f"MODERATION · {action.upper()}",
                                  description=f"**Member:** {target_text}\n**Moderator:** {ctx.author.mention}\n**Case:** #{case_id}\n**Reason:** {reason[:900]}",
                                  colour=discord.Colour.dark_grey())
            await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())

    async def record_case(self, ctx: commands.Context, action: str, target: discord.Member | None, reason: str) -> int:
        config = self.config(ctx.guild.id)
        case_id = max((int(x.get("id", 0)) for x in config["moderationCases"] if isinstance(x, dict)), default=0) + 1
        config["moderationCases"].insert(0, {
            "id": case_id, "action": action.upper(), "memberId": str(target.id) if target else None,
            "moderatorId": str(ctx.author.id), "reason": reason[:1000],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        del config["moderationCases"][1000:]
        await self.bot.save_database()
        await self.log_case(ctx, action, target, reason, case_id)
        return case_id

    @commands.hybrid_command(name="warn", description="Issue a warning to a member.")
    @commands.guild_only()
    async def warn(self, ctx: commands.Context, member: discord.Member, *, reason: str = "No reason provided") -> None:
        if not can_moderate(ctx) or not self.hierarchy_ok(ctx, member):
            return await ctx.reply("You lack permission or cannot moderate that member.", mention_author=False)
        config = self.config(ctx.guild.id)
        warning_id = max((int(x.get("id", 0)) for x in config["warnings"] if isinstance(x, dict)), default=0) + 1
        record = {"id": warning_id, "memberId": str(member.id), "moderatorId": str(ctx.author.id),
                  "reason": reason[:800], "timestamp": datetime.now(timezone.utc).isoformat()}
        config["warnings"].append(record)
        config["warningHistory"].insert(0, record.copy())
        del config["warningHistory"][1000:]
        case_id = await self.record_case(ctx, "WARN", member, reason)
        await ctx.reply(f"⚠️ Warned {member.mention}. Warning #{warning_id} · Case #{case_id}.", mention_author=False)

    @commands.hybrid_command(name="warnings", description="View a member's active warnings.")
    @commands.guild_only()
    async def warnings(self, ctx: commands.Context, member: discord.Member) -> None:
        if not can_moderate(ctx) and member.id != ctx.author.id:
            return await ctx.reply("You can only view your own warnings.", mention_author=False)
        rows = [x for x in self.config(ctx.guild.id)["warnings"] if x.get("memberId") == str(member.id)]
        lines = [f"**#{x['id']}** · {x['reason'][:180]}" for x in rows[-15:]]
        await ctx.reply(f"Warnings for {member.mention}\n" + ("\n".join(lines) or "No active warnings."), mention_author=False)

    @commands.hybrid_command(name="clear-warnings", description="Clear all active warnings for a member.")
    @commands.guild_only()
    async def clear_warnings(self, ctx: commands.Context, member: discord.Member, *, reason: str = "Cleared by staff") -> None:
        if not can_moderate(ctx) or not self.hierarchy_ok(ctx, member):
            return await ctx.reply("You lack permission or cannot moderate that member.", mention_author=False)
        config = self.config(ctx.guild.id)
        before = len(config["warnings"])
        config["warnings"] = [x for x in config["warnings"] if x.get("memberId") != str(member.id)]
        removed = before - len(config["warnings"])
        await self.record_case(ctx, "CLEAR_WARNINGS", member, f"Removed {removed} warnings. {reason}")
        await ctx.reply(f"Cleared {removed} active warning(s) for {member.mention}.", mention_author=False)

    @commands.hybrid_command(name="timeout", description="Temporarily timeout a member.")
    @commands.guild_only()
    async def timeout(self, ctx: commands.Context, member: discord.Member, duration: str, *, reason: str = "No reason provided") -> None:
        delta = duration_delta(duration)
        if not delta or delta > timedelta(days=28):
            return await ctx.reply("Use a duration such as 10m, 2h, or 1d (maximum 28 days).", mention_author=False)
        if not can_moderate(ctx) or not self.hierarchy_ok(ctx, member):
            return await ctx.reply("You lack permission or cannot moderate that member.", mention_author=False)
        try:
            await member.timeout(datetime.now(timezone.utc) + delta, reason=f"{ctx.author}: {reason}")
        except discord.HTTPException:
            return await ctx.reply("Discord rejected the timeout. Check Moderate Members and role hierarchy.", mention_author=False)
        case_id = await self.record_case(ctx, "TIMEOUT", member, f"{duration}: {reason}")
        await ctx.reply(f"Timed out {member.mention} for {duration}. Case #{case_id}.", mention_author=False)

    @commands.hybrid_command(name="untimeout", description="Remove a member's timeout.")
    @commands.guild_only()
    async def untimeout(self, ctx: commands.Context, member: discord.Member, *, reason: str = "Timeout removed") -> None:
        if not can_moderate(ctx) or not self.hierarchy_ok(ctx, member):
            return await ctx.reply("You lack permission or cannot moderate that member.", mention_author=False)
        try:
            await member.timeout(None, reason=f"{ctx.author}: {reason}")
        except discord.HTTPException:
            return await ctx.reply("Could not remove that timeout.", mention_author=False)
        case_id = await self.record_case(ctx, "UNTIMEOUT", member, reason)
        await ctx.reply(f"Timeout removed for {member.mention}. Case #{case_id}.", mention_author=False)

    @commands.hybrid_command(name="kick", description="Kick a member from the server.")
    @commands.guild_only()
    async def kick(self, ctx: commands.Context, member: discord.Member, *, reason: str = "No reason provided") -> None:
        if not (owner(ctx) or ctx.author.guild_permissions.kick_members) or not self.hierarchy_ok(ctx, member):
            return await ctx.reply("You lack Kick Members permission or cannot moderate that member.", mention_author=False)
        try:
            await member.kick(reason=f"{ctx.author}: {reason}")
        except discord.HTTPException:
            return await ctx.reply("Discord rejected the kick. Check permissions and role hierarchy.", mention_author=False)
        case_id = await self.record_case(ctx, "KICK", member, reason)
        await ctx.reply(f"Kicked {member} · Case #{case_id}.", mention_author=False)

    @commands.hybrid_command(name="ban", description="Ban a member from the server.")
    @commands.guild_only()
    async def ban(self, ctx: commands.Context, member: discord.Member, *, reason: str = "No reason provided") -> None:
        if not (owner(ctx) or ctx.author.guild_permissions.ban_members) or not self.hierarchy_ok(ctx, member):
            return await ctx.reply("You lack Ban Members permission or cannot moderate that member.", mention_author=False)
        try:
            await member.ban(reason=f"{ctx.author}: {reason}", delete_message_seconds=0)
        except discord.HTTPException:
            return await ctx.reply("Discord rejected the ban. Check permissions and role hierarchy.", mention_author=False)
        case_id = await self.record_case(ctx, "BAN", member, reason)
        await ctx.reply(f"Banned {member} · Case #{case_id}.", mention_author=False)

    @commands.hybrid_command(name="purge", description="Delete recent messages in this channel.")
    @commands.guild_only()
    async def purge(self, ctx: commands.Context, amount: commands.Range[int, 1, 100]) -> None:
        if not (owner(ctx) or ctx.author.guild_permissions.manage_messages):
            return await ctx.reply("You need Manage Messages.", mention_author=False)
        if not isinstance(ctx.channel, discord.TextChannel):
            return await ctx.reply("Use this in a text channel.", mention_author=False)
        deleted = await ctx.channel.purge(limit=amount + (0 if ctx.interaction else 1), bulk=True)
        await ctx.send(f"Deleted {len(deleted)} message(s).", delete_after=5)

    @commands.hybrid_command(name="mute", description="Alias for a timed member timeout.")
    @commands.guild_only()
    async def mute(self, ctx: commands.Context, member: discord.Member, duration: str = "10m", *, reason: str = "No reason provided") -> None:
        delta = duration_delta(duration)
        if not delta or delta > timedelta(days=28):
            return await ctx.reply("Use a duration such as 10m, 2h, or 1d (maximum 28 days).", mention_author=False)
        if not can_moderate(ctx) or not self.hierarchy_ok(ctx, member):
            return await ctx.reply("You lack permission or cannot moderate that member.", mention_author=False)
        try:
            await member.timeout(datetime.now(timezone.utc) + delta, reason=f"{ctx.author}: {reason}")
        except discord.HTTPException:
            return await ctx.reply("Discord rejected the timeout. Check permissions and role hierarchy.", mention_author=False)
        case_id = await self.record_case(ctx, "TIMEOUT", member, f"{duration}: {reason}")
        await ctx.reply(f"Timed out {member.mention} for {duration}. Case #{case_id}.", mention_author=False)

    @commands.hybrid_command(name="unmute", description="Remove a member timeout.")
    @commands.guild_only()
    async def unmute(self, ctx: commands.Context, member: discord.Member, *, reason: str = "Timeout removed") -> None:
        if not can_moderate(ctx) or not self.hierarchy_ok(ctx, member):
            return await ctx.reply("You lack permission or cannot moderate that member.", mention_author=False)
        try:
            await member.timeout(None, reason=f"{ctx.author}: {reason}")
        except discord.HTTPException:
            return await ctx.reply("Could not remove that timeout.", mention_author=False)
        case_id = await self.record_case(ctx, "UNTIMEOUT", member, reason)
        await ctx.reply(f"Timeout removed for {member.mention}. Case #{case_id}.", mention_author=False)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Moderation(bot))
