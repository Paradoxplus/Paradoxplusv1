"""Configured rank management commands."""
from __future__ import annotations

import logging
from datetime import datetime, timezone

import discord
from discord.ext import commands

log = logging.getLogger("paradoxplus.ranks")
PROMOTION_CEILING_ROLE_ID = "1572968552313520277"


def is_owner(ctx: commands.Context) -> bool:
    return bool(ctx.bot.owner_id and ctx.author.id == ctx.bot.owner_id)


class Ranks(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    def config(self, guild_id: int) -> dict:
        config = self.bot.database.setdefault("guilds", {}).setdefault(
            str(guild_id), {"ranks": [], "history": [], "ignoredRoleIds": []}
        )
        for key in ("ranks", "history", "ignoredRoleIds"):
            if not isinstance(config.get(key), list):
                config[key] = []
        return config

    def ordered(self, guild: discord.Guild, config: dict) -> list[tuple[dict, discord.Role]]:
        found = []
        for item in config["ranks"]:
            role_id = item.get("id") if isinstance(item, dict) else None
            if str(role_id).isdigit():
                role = guild.get_role(int(role_id))
                if role:
                    found.append((item, role))
        return sorted(found, key=lambda pair: pair[1].position)

    def current(self, member: discord.Member, ordered: list[tuple[dict, discord.Role]]):
        for item, role in reversed(ordered):
            if role in member.roles:
                return item, role
        return None

    async def apply(self, ctx: commands.Context, member: discord.Member, desired: discord.Role,
                    action: str, reason: str | None) -> None:
        if member.id == ctx.author.id and not is_owner(ctx):
            return await ctx.reply("Only whitelisted owners can assign ranks to themselves.", mention_author=False)
        if self.bot.owner_id and member.id == self.bot.owner_id:
            return await ctx.reply("The bot owner is protected from rank changes.", mention_author=False)
        me = ctx.guild.me
        if me is None:
            me = await ctx.guild.fetch_member(self.bot.user.id)
        if desired >= me.top_role or not desired.is_assignable():
            return await ctx.reply("I can't manage that rank role. Move my bot role above it.", mention_author=False)
        config = self.config(ctx.guild.id)
        old = self.current(member, self.ordered(ctx.guild, config))
        try:
            if desired not in member.roles:
                await member.add_roles(desired, reason=f"Rank {action.lower()} by {ctx.author}")
        except discord.HTTPException:
            log.exception("Rank role assignment failed")
            return await ctx.reply("Discord rejected the role update. Check Manage Roles and role hierarchy.", mention_author=False)
        config["history"].insert(0, {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "memberId": str(member.id), "actorId": str(ctx.author.id), "action": action,
            "oldRankId": str(old[1].id) if old else None, "newRankId": str(desired.id),
            "reason": reason,
        })
        del config["history"][1000:]
        await self.bot.save_database()
        verb = {"PROMOTED": "promoted", "DEMOTED": "demoted"}.get(action, "rank updated")
        previous = old[1].mention if old else "Unranked"
        await ctx.reply(f"✅ {member.mention} {verb}: {previous} → {desired.mention}", mention_author=False)
        log_channel = ctx.guild.get_channel(int(config["logChannelId"])) if str(config.get("logChannelId", "")).isdigit() else None
        if isinstance(log_channel, discord.TextChannel):
            await log_channel.send(f"**{action}** · {member.mention} · {previous} → {desired.mention}\nBy: {ctx.author.mention}\nReason: {reason or 'Not provided'}")
        announce = ctx.guild.get_channel(int(config["announceChannelId"])) if str(config.get("announceChannelId", "")).isdigit() else None
        if isinstance(announce, discord.TextChannel):
            await announce.send(f"✦ {member.mention} {verb} by {ctx.author.mention}!\nNew rank: {desired.mention}",
                                allowed_mentions=discord.AllowedMentions(users=[member, ctx.author], roles=[desired]))

    def can_manage(self, ctx: commands.Context) -> bool:
        return is_owner(ctx) or ctx.author.guild_permissions.administrator or ctx.author.guild_permissions.manage_roles

    @commands.hybrid_command(name="promote", description="Promote a member to the next configured rank.")
    @commands.guild_only()
    async def promote(self, ctx: commands.Context, member: discord.Member, *, reason: str | None = None) -> None:
        if not self.can_manage(ctx):
            return await ctx.reply("You need Manage Roles or Administrator.", mention_author=False)
        config = self.config(ctx.guild.id)
        ordered = self.ordered(ctx.guild, config)
        if len(ordered) < 2:
            return await ctx.reply("Configure at least two ranks first.", mention_author=False)
        ceiling = next((i for i, (_, role) in enumerate(ordered) if str(role.id) == PROMOTION_CEILING_ROLE_ID), -1)
        if ceiling < 0:
            return await ctx.reply(f"Promotion is disabled: add <@&{PROMOTION_CEILING_ROLE_ID}> to /rank-config first.", mention_author=False)
        current = self.current(member, ordered)
        index = next((i for i, (item, _) in enumerate(ordered) if current and item.get("id") == current[0].get("id")), -1)
        if index >= ceiling:
            return await ctx.reply("This member has reached the promotion ceiling.", mention_author=False)
        await self.apply(ctx, member, ordered[index + 1][1], "PROMOTED", reason)

    @commands.hybrid_command(name="demote", description="Demote a member by one or more configured ranks.")
    @commands.guild_only()
    async def demote(self, ctx: commands.Context, member: discord.Member, steps: commands.Range[int, 1, 100] = 1,
                     *, reason: str | None = None) -> None:
        if not self.can_manage(ctx):
            return await ctx.reply("You need Manage Roles or Administrator.", mention_author=False)
        config = self.config(ctx.guild.id)
        ordered = self.ordered(ctx.guild, config)
        current = self.current(member, ordered)
        if not current:
            return await ctx.reply("That member has no configured rank.", mention_author=False)
        index = next((i for i, (item, _) in enumerate(ordered) if item.get("id") == current[0].get("id")), -1)
        destination = index - steps
        if destination < 0:
            return await ctx.reply(f"That member cannot be demoted {steps} rank(s).", mention_author=False)
        await self.apply(ctx, member, ordered[destination][1], "DEMOTED", reason)

    @commands.hybrid_command(name="setrank", description="Assign a configured rank to a member.")
    @commands.guild_only()
    async def setrank(self, ctx: commands.Context, member: discord.Member, role: discord.Role,
                      *, reason: str | None = None) -> None:
        if not self.can_manage(ctx):
            return await ctx.reply("You need Manage Roles or Administrator.", mention_author=False)
        config = self.config(ctx.guild.id)
        if not any(str(item.get("id")) == str(role.id) for item in config["ranks"] if isinstance(item, dict)):
            return await ctx.reply("That role isn't in the configured rank hierarchy. Add it first.", mention_author=False)
        await self.apply(ctx, member, role, "SET", reason)

    @commands.hybrid_group(name="rank-config", description="Configure the server rank hierarchy.", invoke_without_command=True)
    @commands.guild_only()
    async def rank_config(self, ctx: commands.Context) -> None:
        if not self.can_manage(ctx):
            return await ctx.reply("You need Manage Roles or Administrator.", mention_author=False)
        config = self.config(ctx.guild.id)
        ordered = self.ordered(ctx.guild, config)
        lines = [f"{i}. {role.mention}" for i, (_, role) in enumerate(ordered, 1)]
        await ctx.reply("\\n".join(lines) or "No ranks configured.", mention_author=False)

    @rank_config.command(name="add", description="Add a role to the rank hierarchy.")
    async def rank_config_add(self, ctx: commands.Context, role: discord.Role) -> None:
        if not self.can_manage(ctx):
            return await ctx.reply("You need Manage Roles or Administrator.", mention_author=False)
        if role.is_default() or role.managed or not role.is_assignable():
            return await ctx.reply("Choose a normal assignable server role.", mention_author=False)
        config = self.config(ctx.guild.id)
        config["ranks"] = [item for item in config["ranks"] if str(item.get("id")) != str(role.id)]
        config["ranks"].append({"id": str(role.id), "position": len(config["ranks"]) + 1})
        config["ranks"] = [{"id": item["id"], "position": i + 1} for i, item in enumerate(config["ranks"])]
        config["ignoredRoleIds"] = [x for x in config["ignoredRoleIds"] if str(x) != str(role.id)]
        await self.bot.save_database()
        await ctx.reply(f"Added {role.mention} to the rank hierarchy.", mention_author=False)

    @rank_config.command(name="remove", description="Remove a role from the rank hierarchy.")
    async def rank_config_remove(self, ctx: commands.Context, role: discord.Role) -> None:
        if not self.can_manage(ctx):
            return await ctx.reply("You need Manage Roles or Administrator.", mention_author=False)
        config = self.config(ctx.guild.id)
        before = len(config["ranks"])
        config["ranks"] = [item for item in config["ranks"] if str(item.get("id")) != str(role.id)]
        if len(config["ranks"]) == before:
            return await ctx.reply("That role is not configured as a rank.", mention_author=False)
        config["ranks"] = [{"id": item["id"], "position": i + 1} for i, item in enumerate(config["ranks"])]
        await self.bot.save_database()
        await ctx.reply(f"Removed {role.mention} from rank detection. Existing member roles were not changed.", mention_author=False)

    @rank_config.command(name="ignore", description="Exclude a role from rank detection.")
    async def rank_config_ignore(self, ctx: commands.Context, role: discord.Role) -> None:
        if not self.can_manage(ctx):
            return await ctx.reply("You need Manage Roles or Administrator.", mention_author=False)
        config = self.config(ctx.guild.id)
        config["ranks"] = [item for item in config["ranks"] if str(item.get("id")) != str(role.id)]
        if str(role.id) not in [str(x) for x in config["ignoredRoleIds"]]:
            config["ignoredRoleIds"].append(str(role.id))
        config["ranks"] = [{"id": item["id"], "position": i + 1} for i, item in enumerate(config["ranks"])]
        await self.bot.save_database()
        await ctx.reply(f"Excluded {role.mention} from rank detection.", mention_author=False)

    @rank_config.command(name="unignore", description="Allow a role to be detected as a rank.")
    async def rank_config_unignore(self, ctx: commands.Context, role: discord.Role) -> None:
        if not self.can_manage(ctx):
            return await ctx.reply("You need Manage Roles or Administrator.", mention_author=False)
        config = self.config(ctx.guild.id)
        config["ignoredRoleIds"] = [x for x in config["ignoredRoleIds"] if str(x) != str(role.id)]
        await self.bot.save_database()
        await ctx.reply(f"Removed {role.mention} from the exclusion list.", mention_author=False)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Ranks(bot))
