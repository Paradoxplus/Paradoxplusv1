"""Audit-log based anti-nuke protection for the configured production guild."""
from __future__ import annotations
import logging, time
from datetime import timedelta
from collections import defaultdict, deque
import discord
from discord.ext import commands

log=logging.getLogger("paradoxplus.antinuke")
PROTECTED_GUILD_ID=1572968551973654528
BOT_OWNER_ID=1367968697884606524
DANGEROUS=(
    "administrator","ban_members","kick_members","manage_guild","manage_roles",
    "manage_channels","manage_webhooks","manage_messages","mention_everyone",
    "manage_events","manage_nicknames","manage_emojis","manage_emojis_and_stickers",
    "manage_threads",
)

class AntiNuke(commands.Cog):
    def __init__(self,bot):
        self.bot=bot
        self.windows=defaultdict(deque)
        self.locks=set()

    def cfg(self,guild):
        return self.bot.database.setdefault("guilds",{}).setdefault(str(guild.id),{})

    def trusted(self,guild,user_id):
        cfg=self.cfg(guild)
        return bool(user_id and (user_id==guild.owner_id or user_id==BOT_OWNER_ID or
            (self.bot.user and user_id==self.bot.user.id) or
            user_id in [int(x) for x in cfg.get("antiNukeWhitelist",[]) if str(x).isdigit()] or
            user_id in [int(x) for x in cfg.get("antiNukeBotWhitelist",[]) if str(x).isdigit()]))

    async def alert(self,guild,text):
        try:
            user=await self.bot.fetch_user(BOT_OWNER_ID)
            embed=discord.Embed(title="🛡️ Paradoxplus • Security Alert",description=text[:3800],colour=discord.Colour.dark_grey())
            embed.add_field(name="Server",value=f"{guild.name}\n{guild.id}",inline=False)
            await user.send(embed=embed)
        except Exception:
            log.exception("Could not DM anti-nuke owner")

    async def audit_executor(self,guild,action,target_id=None,max_age=45):
        try:
            async for entry in guild.audit_logs(limit=20,action=action):
                age=(discord.utils.utcnow()-entry.created_at).total_seconds()
                if 0<=age<=max_age and (target_id is None or (entry.target and entry.target.id==target_id)):
                    return entry
        except discord.Forbidden:
            await self.alert(guild,"Audit log access denied. Give the bot View Audit Log permission.")
        except discord.HTTPException:
            log.exception("Audit log lookup failed")
        return None

    async def destructive(self,guild,actor_id,kind,detail):
        if guild.id!=PROTECTED_GUILD_ID or not actor_id or self.trusted(guild,actor_id): return
        now=time.monotonic(); key=(guild.id,actor_id,kind); q=self.windows[key]
        while q and now-q[0]>12: q.popleft()
        q.append(now)
        if len(q)<3:
            await self.alert(guild,f"Suspicious activity: {detail}\nActor: <@{actor_id}>\nCount: {len(q)}/3 in 12 seconds.")
            return
        lock=(guild.id,actor_id)
        if lock in self.locks: return
        self.locks.add(lock)
        try:
            member=guild.get_member(actor_id) or await guild.fetch_member(actor_id)
            if member and member.bannable:
                await member.ban(reason="Paradoxplus anti-nuke: confirmed rapid destructive activity")
                await self.alert(guild,f"Blocked rapid destructive activity and banned <@{actor_id}>. Trigger: {detail}")
            else:
                await self.alert(guild,f"Detected confirmed rapid destructive activity by <@{actor_id}>, but the bot cannot ban this actor. Check role hierarchy.")
        except discord.HTTPException:
            await self.alert(guild,f"Detected confirmed rapid destructive activity by <@{actor_id}>, but Discord rejected enforcement. Trigger: {detail}")
        finally:
            self.locks.discard(lock); self.windows.pop(key,None)

    @commands.Cog.listener()
    async def on_guild_role_create(self,role):
        if role.guild.id!=PROTECTED_GUILD_ID: return
        entry=await self.audit_executor(role.guild,discord.AuditLogAction.role_create,role.id)
        if not entry or not entry.user:
            if any(getattr(role.permissions,p,False) for p in DANGEROUS):
                await self.alert(role.guild,f"Dangerous role created but executor could not be identified: {role.name} ({role.id}). No automatic deletion was attempted.")
            return
        if any(getattr(role.permissions,p,False) for p in DANGEROUS) and not self.trusted(role.guild,entry.user.id):
            try:
                if role.is_assignable(): await role.delete(reason="Paradoxplus anti-nuke: unauthorized dangerous role")
            except discord.HTTPException: log.exception("Could not delete dangerous role")
            await self.destructive(role.guild,entry.user.id,"dangerous-role","created dangerous-permission role "+role.name)
        else:
            await self.destructive(role.guild,entry.user.id,"role-create","created role "+role.name)

    @commands.Cog.listener()
    async def on_guild_role_update(self,before,after):
        if after.guild.id!=PROTECTED_GUILD_ID: return
        added=[p for p in DANGEROUS if not getattr(before.permissions,p,False) and getattr(after.permissions,p,False)]
        if not added: return
        entry=await self.audit_executor(after.guild,discord.AuditLogAction.role_update,after.id)
        if not entry or not entry.user:
            await self.alert(after.guild,f"Role {after.name} gained dangerous permissions, but executor is unknown. Review audit logs.")
            return
        if self.trusted(after.guild,entry.user.id): return
        try: await after.edit(permissions=before.permissions,reason="Paradoxplus anti-nuke: revert dangerous permission escalation")
        except discord.HTTPException: log.exception("Could not revert dangerous role permissions")
        await self.destructive(after.guild,entry.user.id,"role-permissions","granted dangerous role permissions")

    @commands.Cog.listener()
    async def on_member_update(self,before,after):
        if after.guild.id!=PROTECTED_GUILD_ID: return
        added=[r for r in after.roles if r not in before.roles and any(getattr(r.permissions,p,False) for p in DANGEROUS)]
        if not added: return
        entry=await self.audit_executor(after.guild,discord.AuditLogAction.member_role_update,after.id)
        if not entry or not entry.user:
            await self.alert(after.guild,f"{after.mention} received a dangerous role, but executor is unknown.")
            return
        if self.trusted(after.guild,entry.user.id): return
        try: await after.remove_roles(*added,reason="Paradoxplus anti-nuke: revert dangerous role assignment")
        except discord.HTTPException: log.exception("Could not remove dangerous role")
        await self.destructive(after.guild,entry.user.id,"dangerous-role-assignment","assigned dangerous role(s)")

    @commands.Cog.listener()
    async def on_guild_channel_delete(self,channel):
        guild=channel.guild
        if guild.id!=PROTECTED_GUILD_ID: return
        entry=await self.audit_executor(guild,discord.AuditLogAction.channel_delete,channel.id)
        if not entry or not entry.user:
            await self.alert(guild,f"Channel deleted but executor could not be identified: {channel.name}. Review audit logs.")
            return
        await self.destructive(guild,entry.user.id,"channel-delete","deleted channel "+channel.name)
        await self.alert(guild,f"Channel deletion detected: {channel.name}. The original channel structure is not automatically recreated by this first Python port.")

    @commands.Cog.listener()
    async def on_guild_role_delete(self,role):
        if role.guild.id!=PROTECTED_GUILD_ID: return
        entry=await self.audit_executor(role.guild,discord.AuditLogAction.role_delete,role.id)
        if not entry or not entry.user:
            await self.alert(role.guild,f"Role deleted but executor unknown: {role.name}.")
            return
        await self.destructive(role.guild,entry.user.id,"role-delete","deleted role "+role.name)

    @commands.Cog.listener()
    async def on_member_ban(self,guild,user):
        if guild.id!=PROTECTED_GUILD_ID: return
        await discord.utils.sleep_until(discord.utils.utcnow()+timedelta(seconds=1))
        try:
            async for entry in guild.audit_logs(limit=50,action=discord.AuditLogAction.ban):
                if (discord.utils.utcnow()-entry.created_at).total_seconds()>12: break
                if entry.user and not self.trusted(guild,entry.user.id):
                    await self.destructive(guild,entry.user.id,"mass-ban","banned members rapidly")
        except discord.HTTPException: log.exception("Mass-ban audit scan failed")

    @commands.hybrid_group(name="antinuke",description="Configure server anti-nuke protection.",invoke_without_command=True)
    @commands.guild_only()
    async def antinuke(self,ctx):
        if not (ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator or ctx.author.id==BOT_OWNER_ID):
            return await ctx.reply("You need Manage Server or Administrator.",mention_author=False)
        cfg=self.cfg(ctx.guild)
        await ctx.reply(f"Protected server: {PROTECTED_GUILD_ID}\nWhitelist entries: {len(cfg.get('antiNukeWhitelist',[]))}\nBot whitelist entries: {len(cfg.get('antiNukeBotWhitelist',[]))}\nProtection handlers are active for the configured server.",mention_author=False)

    @antinuke.command(name="whitelist-add",description="Trust a member for anti-nuke protection.")
    async def whitelist_add(self,ctx,member:discord.Member):
        if not (ctx.author.guild_permissions.administrator or ctx.author.id==BOT_OWNER_ID): return await ctx.reply("Administrator only.",mention_author=False)
        cfg=self.cfg(ctx.guild); rows=cfg.setdefault("antiNukeWhitelist",[])
        if str(member.id) not in [str(x) for x in rows]: rows.append(str(member.id))
        await self.bot.save_database(); await ctx.reply(f"Added {member.mention} to the anti-nuke whitelist.",mention_author=False)

    @antinuke.command(name="whitelist-remove",description="Remove a trusted member.")
    async def whitelist_remove(self,ctx,member:discord.Member):
        if not (ctx.author.guild_permissions.administrator or ctx.author.id==BOT_OWNER_ID): return await ctx.reply("Administrator only.",mention_author=False)
        cfg=self.cfg(ctx.guild); cfg["antiNukeWhitelist"]=[str(x) for x in cfg.get("antiNukeWhitelist",[]) if str(x)!=str(member.id)]
        await self.bot.save_database(); await ctx.reply(f"Removed {member.mention} from the anti-nuke whitelist.",mention_author=False)

async def setup(bot): await bot.add_cog(AntiNuke(bot))
