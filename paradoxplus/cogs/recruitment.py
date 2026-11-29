"""Recruitment commands ported from the Node.js bot."""
from __future__ import annotations

import logging
import discord
from discord.ext import commands

log = logging.getLogger("paradoxplus.recruitment")
RECRUIT_ROLE_IDS = ("1572968552208797698",)
RECRUIT_CHANNEL_ID = "1572968553617817769"
NICK_PREFIX = "! Σ᙭ヽ "


def is_owner(ctx: commands.Context) -> bool:
    return bool(ctx.bot.owner_id and ctx.author.id == ctx.bot.owner_id)


class Recruitment(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    async def _apply_perks(self, guild: discord.Guild, member: discord.Member) -> list[str]:
        notes: list[str] = []
        me = guild.me
        if me is None:
            me = await guild.fetch_member(self.bot.user.id)
        for role_id in RECRUIT_ROLE_IDS:
            role = guild.get_role(int(role_id))
            if role is None:
                notes.append(f"Recruit role {role_id} was not found.")
            elif role >= me.top_role or not role.is_assignable():
                notes.append(f"Cannot assign {role.name}; check Manage Roles and role hierarchy.")
            else:
                try:
                    await member.add_roles(role, reason="Paradoxplus recruitment reward")
                except discord.HTTPException as exc:
                    notes.append(f"Could not assign {role.name}: {exc}")
        current = member.display_name or member.name
        for prefix in ("Exl 么 ", "PX ϟ ", "𝝨𝝬𝗟 么 ", NICK_PREFIX):
            if current.startswith(prefix):
                current = current[len(prefix):]
                break
        desired = (NICK_PREFIX + current)[:32]
        if not me.guild_permissions.manage_nicknames:
            notes.append("I need Manage Nicknames to update the recruit's nickname.")
        elif member.top_role >= me.top_role and guild.owner_id != member.id:
            notes.append("Cannot change this member's nickname because their highest role is equal to or above mine.")
        else:
            try:
                await member.edit(nick=desired, reason="Paradoxplus recruitment nickname")
            except discord.HTTPException as exc:
                notes.append(f"Nickname update failed: {exc}")
        return notes

    @commands.hybrid_command(name="recruit", description="Record a new recruit.")
    @commands.guild_only()
    async def recruit(self, ctx: commands.Context, member: discord.Member) -> None:
        if member.bot:
            return await ctx.reply("Bots cannot be recruited.", mention_author=False)
        if member.id == ctx.author.id:
            return await ctx.reply("You cannot recruit yourself.", mention_author=False)
        try:
            result = await self.bot.store.record_recruit(
                str(ctx.guild.id), str(member.id), str(ctx.author.id),
                "slash" if ctx.interaction else "prefix", member.nick,
            )
        except Exception:
            log.exception("Recruitment database write failed")
            return await ctx.reply("Recruitment storage is unavailable. Check PostgreSQL.", mention_author=False)
        if result["duplicate"]:
            return await ctx.reply("That member has already been recorded as a recruit in this server.", mention_author=False)
        notes = await self._apply_perks(ctx.guild, member)
        channel = ctx.guild.get_channel(int(RECRUIT_CHANNEL_ID))
        if isinstance(channel, discord.TextChannel):
            embed = discord.Embed(
                title="New recruit",
                description=f"{member.mention} joined the team.\n\n**Recruited by:** {ctx.author.mention}\n**Total recruits:** {result['total']}",
                colour=discord.Colour.dark_grey(),
            )
            await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions(users=[member, ctx.author]))
        message = "Recruit recorded."
        if notes:
            message += "\n\n" + "\n".join("• " + note for note in notes)
        await ctx.reply(message, mention_author=False)

    @commands.hybrid_command(name="unrecruit", description="Remove a recruit record.")
    @commands.guild_only()
    async def unrecruit(self, ctx: commands.Context, member: discord.Member) -> None:
        if not (is_owner(ctx) or ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator):
            return await ctx.reply("You need Manage Server or Administrator to unrecruit members.", mention_author=False)
        record = await self.bot.store.remove_recruit(str(ctx.guild.id), str(member.id))
        if not record:
            return await ctx.reply("That member is not recorded as a recruit.", mention_author=False)
        notes = []
        me = ctx.guild.me
        for role_id in RECRUIT_ROLE_IDS:
            role = ctx.guild.get_role(int(role_id))
            if role and role in member.roles and role < me.top_role:
                try:
                    await member.remove_roles(role, reason="Paradoxplus unrecruit")
                    notes.append("Removed " + role.name)
                except discord.HTTPException as exc:
                    notes.append("Could not remove " + role.name + ": " + str(exc))
        if record.get("nickname_saved") and me.guild_permissions.manage_nicknames:
            try:
                await member.edit(nick=record.get("original_nickname"), reason="Restore nickname after unrecruit")
                notes.append("Original nickname restored")
            except discord.HTTPException as exc:
                notes.append("Nickname restore failed: " + str(exc))
        await ctx.reply("Recruit record removed. " + ("\n".join(notes) if notes else ""), mention_author=False)

    @commands.hybrid_command(name="recruits", description="Show the recruitment leaderboard.")
    @commands.guild_only()
    async def recruits(self, ctx: commands.Context, period: str = "all") -> None:
        period = period.lower()
        if period not in {"daily", "weekly", "monthly", "all"}:
            return await ctx.reply("Use daily, weekly, monthly, or all.", mention_author=False)
        rows = await self.bot.store.recruit_leaderboard(str(ctx.guild.id), period)
        lines = [f"**{i}.** <@{row['recruiter_id']}> — **{row['total']}** recruits"
                 for i, row in enumerate(rows, 1)]
        await ctx.reply("\n".join(lines) or "No recruiter records found for this period.", mention_author=False)

    @commands.hybrid_command(name="recruitleaderboard", description="Show the recruitment leaderboard.")
    @commands.guild_only()
    async def recruitleaderboard(self, ctx: commands.Context, period: str = "all") -> None:
        period = period.lower()
        if period not in {"daily", "weekly", "monthly", "all"}:
            return await ctx.reply("Use daily, weekly, monthly, or all.", mention_author=False)
        rows = await self.bot.store.recruit_leaderboard(str(ctx.guild.id), period)
        lines = [f"**{i}.** <@{row['recruiter_id']}> — **{row['total']}**"
                 for i, row in enumerate(rows, 1)]
        await ctx.reply("\\n".join(lines) or "No recruits have been recorded for this period yet.", mention_author=False)

    @commands.hybrid_command(name="recruitstats", description="Show a recruiter's statistics.")
    @commands.guild_only()
    async def recruitstats(self, ctx: commands.Context, member: discord.Member | None = None) -> None:
        target = member or ctx.author
        if target.id != ctx.author.id and not (is_owner(ctx) or ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator):
            return await ctx.reply("You can only view your own profile unless you have Manage Server.", mention_author=False)
        stats = await self.bot.store.recruit_stats(str(ctx.guild.id), str(target.id))
        latest = stats["latest"].strftime("%Y-%m-%d %H:%M UTC") if stats["latest"] else "Never"
        await ctx.reply(
            f"**Recruiter:** {target.mention}\n**All-time:** {stats['total']}\n"
            f"**Last 7 days:** {stats['last_7_days']}\n**Last 30 days:** {stats['last_30_days']}\n"
            f"**Latest recruit:** {latest}", mention_author=False,
        )


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Recruitment(bot))
