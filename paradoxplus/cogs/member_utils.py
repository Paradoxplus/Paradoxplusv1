"""Member lifecycle utilities: welcome, autoroles, AFK, responders and opt-in DMs."""
from __future__ import annotations
import logging,time
import discord
from discord import app_commands
from discord.ext import commands
log=logging.getLogger("paradoxplus.member_utils")

class MemberUtilities(commands.Cog):
 def __init__(self,bot):self.bot=bot
 def cfg(self,g):return self.bot.database.setdefault("guilds",{}).setdefault(str(g.id),{})
 def manager(self,ctx):
  p=ctx.author.guild_permissions
  return bool(ctx.author.id==self.bot.owner_id or p.administrator or p.manage_guild or p.manage_messages)
 @commands.Cog.listener()
 async def on_member_join(self,member):
  if member.bot:return
  cfg=self.cfg(member.guild)
  me=member.guild.me or await member.guild.fetch_member(self.bot.user.id)
  if me.guild_permissions.manage_roles:
   for rid in list(dict.fromkeys(str(x) for x in cfg.get("autoroleIds",[]))):
    role=member.guild.get_role(int(rid)) if rid.isdigit() else None
    if role and not role.managed and role.position<me.top_role.position:
     try:await member.add_roles(role,reason="Configured Paradoxplus autorole")
     except discord.HTTPException:log.exception("Autorole assignment failed")
  cid=cfg.get("welcomeChannelId")
  if not cid:return
  channel=member.guild.get_channel(int(cid)) if str(cid).isdigit() else None
  if not isinstance(channel,discord.TextChannel):return
  raw=cfg.get("welcomeMessage") or "Welcome {user} to {server}! You are member #{memberCount}."
  text=raw.replace("{user}",member.mention).replace("{server}",member.guild.name).replace("{memberCount}",str(member.guild.member_count))
  colour=int(cfg.get("welcomeColor",0x7c5cff))
  e=discord.Embed(description=text[:4000],colour=discord.Colour(colour))
  e.set_author(name=member.guild.name,icon_url=member.guild.icon.url if member.guild.icon else discord.Embed.Empty)
  image=cfg.get("welcomeImageUrl")
  thumb=cfg.get("welcomeThumbnailUrl") or member.display_avatar.url
  if image:e.set_image(url=image)
  if thumb:e.set_thumbnail(url=thumb)
  e.set_footer(text=f"Member #{member.guild.member_count}")
  try:await channel.send(embed=e,allowed_mentions=discord.AllowedMentions(users=[member]))
  except discord.HTTPException:log.exception("Welcome message failed")
 @commands.Cog.listener()
 async def on_message(self,message):
  if not message.guild or message.author.bot:return
  cfg=self.cfg(message.guild);afk=cfg.setdefault("afkUsers",{})
  own=afk.get(str(message.author.id))
  if own:
   afk.pop(str(message.author.id),None);await self.bot.save_database()
   elapsed=max(0,int((time.time()*1000-float(own.get("since",time.time()*1000)))/60000))
   duration="less than a minute" if elapsed<1 else f"{elapsed} minute(s)" if elapsed<60 else f"{elapsed//60} hour(s)"
   try:await message.reply(embed=discord.Embed(title="✦ Welcome back",description=f"{message.author.mention} is no longer AFK. Away for {duration}.",colour=discord.Colour.dark_grey()),mention_author=False)
   except discord.HTTPException:pass
   return
  notices=[]
  for user in message.mentions:
   rec=afk.get(str(user.id))
   if rec and not user.bot and user.id!=message.author.id:
    notices.append(f"{user.mention}: **{str(rec.get('reason') or 'No reason provided')[:180]}**")
  if notices:
   try:await message.reply(embed=discord.Embed(title="✦ AFK notice",description="\n".join(notices[:5]),colour=discord.Colour.dark_grey()),mention_author=False,allowed_mentions=discord.AllowedMentions.none())
   except discord.HTTPException:pass
  content=message.content.lower()
  for item in cfg.get("autoresponders",[]):
   trigger=item.get("trigger")
   response=item.get("response")
   if isinstance(trigger,str) and trigger.lower() in content and isinstance(response,str):
    try:await message.reply(response[:1800],mention_author=False,allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:log.exception("Autoresponder send failed")
    break
 @commands.hybrid_command(name="afk",description="Set or clear your AFK status.")
 @commands.guild_only()
 async def afk(self,ctx,*,reason:str="No reason provided"):
  cfg=self.cfg(ctx.guild);cfg.setdefault("afkUsers",{})[str(ctx.author.id)]={"reason":reason[:300],"since":int(time.time()*1000)}
  await self.bot.save_database();await ctx.reply(f"You're now marked AFK. Reason: {reason[:300]}",mention_author=False)
 @commands.hybrid_group(name="autorole",description="Configure automatic join roles.",invoke_without_command=True)
 @commands.guild_only()
 async def autorole(self,ctx):await ctx.reply("Use autorole add/remove/list/clear.",mention_author=False)
 @autorole.command(name="add",description="Add a role to automatic join roles.")
 async def autorole_add(self,ctx,role:discord.Role):
  if not ctx.author.guild_permissions.manage_roles:return await ctx.reply("Manage Roles required.",mention_author=False)
  me=ctx.guild.me
  if role.managed or role==ctx.guild.default_role or not me or role>=me.top_role:return await ctx.reply("That role cannot be assigned by the bot.",mention_author=False)
  rows=self.cfg(ctx.guild).setdefault("autoroleIds",[])
  if str(role.id) not in [str(x) for x in rows]:rows.append(str(role.id))
  await self.bot.save_database();await ctx.reply(f"Added {role.mention} to autoroles.",mention_author=False)
 @autorole.command(name="remove",description="Remove an automatic join role.")
 async def autorole_remove(self,ctx,role:discord.Role):
  if not ctx.author.guild_permissions.manage_roles:return await ctx.reply("Manage Roles required.",mention_author=False)
  cfg=self.cfg(ctx.guild);cfg["autoroleIds"]=[str(x) for x in cfg.get("autoroleIds",[]) if str(x)!=str(role.id)]
  await self.bot.save_database();await ctx.reply(f"Removed {role.mention} from autoroles.",mention_author=False)
 @autorole.command(name="list",description="List automatic join roles.")
 async def autorole_list(self,ctx):
  rows=self.cfg(ctx.guild).get("autoroleIds",[]);names=[r.mention for x in rows if (r:=ctx.guild.get_role(int(x)) if str(x).isdigit() else None)]
  await ctx.reply("Configured autoroles: "+(", ".join(names) if names else "None"),mention_author=False,allowed_mentions=discord.AllowedMentions.none())
 @autorole.command(name="clear",description="Clear automatic join roles.")
 async def autorole_clear(self,ctx):
  if not ctx.author.guild_permissions.manage_roles:return await ctx.reply("Manage Roles required.",mention_author=False)
  self.cfg(ctx.guild)["autoroleIds"]=[];await self.bot.save_database();await ctx.reply("Autoroles cleared.",mention_author=False)
 @commands.hybrid_group(name="autoresponder",description="Manage keyword autoresponders.",invoke_without_command=True)
 @commands.guild_only()
 async def autoresponder(self,ctx):await ctx.reply("Use autoresponder add/remove/list.",mention_author=False)
 @autoresponder.command(name="add",description="Add a keyword response.")
 async def responder_add(self,ctx,trigger:str,*,response:str):
  if not self.manager(ctx):return await ctx.reply("Manage Messages or Manage Server required.",mention_author=False)
  trigger=trigger.strip();response=response.strip();rows=self.cfg(ctx.guild).setdefault("autoresponders",[])
  if len(trigger)<2 or len(trigger)>100 or not response or len(response)>1800:return await ctx.reply("Trigger must be 2–100 chars and response 1–1800 chars.",mention_author=False)
  if any(x.get("trigger","").lower()==trigger.lower() for x in rows):return await ctx.reply("That trigger already exists.",mention_author=False)
  if len(rows)>=25:return await ctx.reply("Maximum 25 autoresponders per server.",mention_author=False)
  rows.append({"trigger":trigger,"response":response});await self.bot.save_database();await ctx.reply("Autoresponder added.",mention_author=False)
 @autoresponder.command(name="remove",description="Remove a keyword response.")
 async def responder_remove(self,ctx,*,trigger:str):
  if not self.manager(ctx):return await ctx.reply("Manage Messages or Manage Server required.",mention_author=False)
  rows=self.cfg(ctx.guild).setdefault("autoresponders",[]);old=len(rows);rows[:]=[x for x in rows if x.get("trigger","").lower()!=trigger.lower()]
  await self.bot.save_database();await ctx.reply("Removed." if len(rows)<old else "Trigger not found.",mention_author=False)
 @autoresponder.command(name="list",description="List keyword responses.")
 async def responder_list(self,ctx):
  rows=self.cfg(ctx.guild).get("autoresponders",[])
  await ctx.reply("\n".join(f"{i+1}. {x.get('trigger')}: {x.get('response','')[:120]}" for i,x in enumerate(rows)) or "No autoresponders configured.",mention_author=False,allowed_mentions=discord.AllowedMentions.none())
 @commands.hybrid_command(name="welcomeset",description="Configure the welcome message.")
 @commands.guild_only()
 async def welcomeset(self,ctx,channel:discord.TextChannel,message:str,color:str="#7C5CFF"):
  if not (ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator or ctx.author.id==self.bot.owner_id):return await ctx.reply("Manage Server required.",mention_author=False)
  import re
  if not re.fullmatch(r"#?[0-9a-fA-F]{6}",color):return await ctx.reply("Color must be a six-digit HEX value.",mention_author=False)
  cfg=self.cfg(ctx.guild);cfg["welcomeChannelId"]=str(channel.id);cfg["welcomeMessage"]=message[:3500];cfg["welcomeColor"]=int(color.lstrip("#"),16)
  await self.bot.save_database();await ctx.reply("Welcome system saved. Placeholders: {user}, {server}, {memberCount}.",mention_author=False)
 @commands.hybrid_command(name="dm-optin",description="Opt in to server announcement DMs.")
 @commands.guild_only()
 async def dm_optin(self,ctx):
  rows=self.cfg(ctx.guild).setdefault("dmOptIns",[])
  if str(ctx.author.id) not in [str(x) for x in rows]:rows.append(str(ctx.author.id))
  await self.bot.save_database();await ctx.reply("You opted in to server announcement DMs. Use dm-optout any time.",mention_author=False)
 @commands.hybrid_command(name="dm-optout",description="Opt out of server announcement DMs.")
 @commands.guild_only()
 async def dm_optout(self,ctx):
  cfg=self.cfg(ctx.guild);cfg["dmOptIns"]=[str(x) for x in cfg.get("dmOptIns",[]) if str(x)!=str(ctx.author.id)]
  await self.bot.save_database();await ctx.reply("You opted out of server announcement DMs.",mention_author=False)
 @commands.hybrid_command(name="dmall",description="Send a message to opted-in server members only.")
 @commands.guild_only()
 async def dmall(self,ctx,*,message:str):
  if not (ctx.author.id==self.bot.owner_id or ctx.author.guild_permissions.administrator):return await ctx.reply("Owner or Administrator only.",mention_author=False)
  if len(message)>1500:return await ctx.reply("Message must be 1,500 characters or fewer.",mention_author=False)
  if not await ctx.send("Confirm sending this message to opted-in members only? Reply YES within 30 seconds."):
   return
  def check(m):return m.author.id==ctx.author.id and m.channel.id==ctx.channel.id and m.content.strip().lower()=="yes"
  try:await self.bot.wait_for("message",check=check,timeout=30)
  except TimeoutError:return await ctx.send("Cancelled.")
  ids=self.cfg(ctx.guild).get("dmOptIns",[]);members=[]
  for x in ids[:100]:
   member=ctx.guild.get_member(int(x)) if str(x).isdigit() else None
   if member and not member.bot:members.append(member)
  sent=failed=0
  for member in members:
   try:await member.send(message);sent+=1
   except discord.HTTPException:failed+=1
  await ctx.send(f"Opted-in recipients processed: {len(members)}. Sent: {sent}. Failed: {failed}. Safety cap: 100.")
async def setup(bot):await bot.add_cog(MemberUtilities(bot))
