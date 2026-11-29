"""Ticket portal, lifecycle, staff controls and transcript export."""
from __future__ import annotations
import io,re,logging
from datetime import datetime,timezone
import discord
from discord import app_commands
from discord.ext import commands
log=logging.getLogger("paradoxplus.tickets")
DEFAULT_CATEGORY_ID=1568943820995961012
TYPES=[("Team Application","Apply to join the team","🛡️"),("General Support","Get help from the support team","🎫"),("Ally","Request an alliance","🤝"),("Merge","Request a clan merge","🔗"),("TVT","Arrange a clan versus clan match","⚔️"),("Paid Promotion","Enquire about paid promotions","📢")]
SLUG={"General Support":"general","Team Application":"team-application","Ally":"ally","Merge":"merge","TVT":"tvt","Paid Promotion":"paid-promotion"}

def ticket_data(channel):
 m=re.match(r"^paradoxplus-ticket:(\d+)(?:\|(.*))?$",channel.topic or "")
 if not m:return None
 d={"ownerId":m.group(1),"claimedBy":None,"priority":"Normal","status":"open","type":"General Support"}
 for item in (m.group(2) or "").split("|"):
  if "=" not in item:continue
  k,v=item.split("=",1)
  if k=="claim" and v.isdigit():d["claimedBy"]=v
  elif k=="priority" and v in ("Low","Normal","High","Urgent"):d["priority"]=v
  elif k=="status" and v in ("open","closed"):d["status"]=v
  elif k=="type":d["type"]=v
 return d

async def set_data(channel,patch):
 d={**(ticket_data(channel) or {}),**patch}
 if not d.get("ownerId"):raise ValueError("Ticket metadata missing")
 parts=["paradoxplus-ticket:"+str(d["ownerId"])]
 for key,val in (("claim",d.get("claimedBy")),("priority",d.get("priority")),("status",d.get("status")),("type",d.get("type"))):
  if val is not None:parts.append(key+"="+str(val))
 await channel.edit(topic="|".join(parts))
 return d

def panel_embed(guild):
 e=discord.Embed(title="Ticket support",colour=discord.Colour.dark_grey(),description=("Choose a category below to open a ticket.\n\n**Available categories**\n> Team Application\n> General Support\n> Paid Promotion\n\n**Team application requirements**\n> LT4+ in Nethpot / SMP / Crystal\n> Active in VC and chat\n> Mature and sensible\n\n**General support includes**\n> Ally Request\n> Merge Request\n> TVT (Clan V/s Clan)\n> Technical Help\n> Staff Report\n> Giveaways Rewards"))
 e.set_footer(text="Paradoxplus • Ticket Support")
 if guild.icon:e.set_thumbnail(url=guild.icon.url)
 return e

class TicketSelect(discord.ui.Select):
 def __init__(self,cog):
  self.cog=cog
  super().__init__(placeholder="Select a ticket category",min_values=1,max_values=1,custom_id="px_ticket_create",options=[discord.SelectOption(label=a,description=b,emoji=c,value=a) for a,b,c in TYPES])
 async def callback(self,interaction):await self.cog.create_from_interaction(interaction,self.values[0])
class TicketPanelView(discord.ui.View):
 def __init__(self,cog):
  super().__init__(timeout=None);self.add_item(TicketSelect(cog))
class TicketCloseView(discord.ui.View):
 def __init__(self):
  super().__init__(timeout=None);self.add_item(discord.ui.Button(label="Close ticket",emoji="🔒",style=discord.ButtonStyle.danger,custom_id="px_ticket_close"))

class Tickets(commands.Cog):
 def __init__(self,bot):
  self.bot=bot;bot.add_view(TicketPanelView(self));bot.add_view(TicketCloseView())
 def cfg(self,guild):return self.bot.database.setdefault("guilds",{}).setdefault(str(guild.id),{})
 def staff(self,member,cfg):
  p=member.guild_permissions
  return bool(member.id==self.bot.owner_id or p.administrator or p.manage_channels or (cfg.get("ticketStaffRoleId") and any(r.id==int(cfg["ticketStaffRoleId"]) for r in member.roles)))
 async def create_from_interaction(self,interaction,kind):
  if not interaction.guild or not isinstance(interaction.user,discord.Member):return await interaction.response.send_message("Tickets can only be opened in a server.",ephemeral=True)
  await interaction.response.defer(ephemeral=True,thinking=True)
  try:
   cfg=self.cfg(interaction.guild);cat_id=int(cfg.get("ticketCategoryId") or DEFAULT_CATEGORY_ID)
   cat=interaction.guild.get_channel(cat_id) or await interaction.guild.fetch_channel(cat_id)
   if not isinstance(cat,discord.CategoryChannel):return await interaction.followup.send("Ticket category not found. Configure ticket settings first.",ephemeral=True)
   member=interaction.user;me=interaction.guild.me or await interaction.guild.fetch_member(self.bot.user.id)
   overwrites={interaction.guild.default_role:discord.PermissionOverwrite(view_channel=False),member:discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True,attach_files=True,embed_links=True),me:discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True,manage_channels=True,attach_files=True,embed_links=True)}
   role=interaction.guild.get_role(int(cfg["ticketStaffRoleId"])) if cfg.get("ticketStaffRoleId") else None
   if role:overwrites[role]=discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True)
   username=re.sub(r"[^a-z0-9-]+","-",member.name.lower()).strip("-")[:45] or "member"
   base=SLUG.get(kind,"general")+"-"+username;name=base;n=2
   while discord.utils.get(cat.text_channels,name=name):name=f"{base}-{n}";n+=1
   ch=await interaction.guild.create_text_channel(name,category=cat,overwrites=overwrites,topic=f"paradoxplus-ticket:{member.id}|priority=Normal|status=open|type={kind}",reason=f"Paradoxplus {kind} ticket opened by {member}")
   e=discord.Embed(title=f"{kind} ticket",description=f"Ticket opened for {member.mention}.\nSend your request here. A staff member will reply when available.",colour=discord.Colour.dark_grey())
   e.add_field(name="Opened by",value=member.mention,inline=True).add_field(name="Category",value=kind,inline=True).add_field(name="Status",value="Open",inline=True)
   e.set_thumbnail(url=member.display_avatar.url);e.set_footer(text="Use the button below to close this ticket")
   await ch.send(content=member.mention,embed=e,view=TicketCloseView(),allowed_mentions=discord.AllowedMentions(users=[member]))
   await interaction.followup.send(f"Ticket created: {ch.mention}",ephemeral=True)
  except Exception:
   log.exception("Ticket creation failed");await interaction.followup.send("Ticket creation failed. Check category and bot permissions.",ephemeral=True)
 async def transcript(self,ch):
  lines=["PARADOXPLUS | TICKET TRANSCRIPT",f"Server: {ch.guild.name}",f"Channel: #{ch.name}",f"Generated: {datetime.now(timezone.utc).isoformat()}"]
  async for m in ch.history(limit=1000,oldest_first=True):
   lines.append(f"[{m.created_at.isoformat()}] {m.author} ({m.author.id}): {m.content}")
   lines.extend("  Attachment: "+a.url for a in m.attachments)
   for e in m.embeds:lines.append("  Embed: "+str(e.title or e.description or "[Embed]")[:500])
  return "\n".join(lines)
 async def archive(self,ch,actor,reason):
  d=ticket_data(ch);cfg=self.cfg(ch.guild);cat=ch.guild.get_channel(int(cfg.get("ticketCategoryId") or DEFAULT_CATEGORY_ID))
  target=discord.utils.get(ch.guild.text_channels,name="ticket-transcripts")
  if not target:
   ow={ch.guild.default_role:discord.PermissionOverwrite(view_channel=False)}
   me=ch.guild.me
   if me:ow[me]=discord.PermissionOverwrite(view_channel=True,send_messages=True,read_message_history=True,attach_files=True,embed_links=True)
   role=ch.guild.get_role(int(cfg["ticketStaffRoleId"])) if cfg.get("ticketStaffRoleId") else None
   if role:ow[role]=discord.PermissionOverwrite(view_channel=True,read_message_history=True)
   target=await ch.guild.create_text_channel("ticket-transcripts",category=cat if isinstance(cat,discord.CategoryChannel) else None,overwrites=ow)
  e=discord.Embed(title="Ticket Transcript Archived",colour=discord.Colour.dark_grey())
  e.add_field(name="Ticket",value=ch.name,inline=True).add_field(name="Ticket ID",value=str(ch.id),inline=True).add_field(name="Closed by",value=str(actor),inline=True)
  e.add_field(name="Owner",value=f"<@{d['ownerId']}>" if d else "Unknown",inline=True).add_field(name="Reason",value=(reason or "No reason provided")[:900],inline=False)
  await target.send(embed=e,file=discord.File(io.BytesIO((await self.transcript(ch)).encode()),filename=f"paradoxplus-{ch.id}-transcript.txt"))
 async def close_ticket(self,ch,actor,reason):
  d=ticket_data(ch)
  if not d:raise ValueError("Not a Paradoxplus ticket")
  await ch.set_permissions(discord.Object(id=int(d["ownerId"])),send_messages=False,add_reactions=False)
  await set_data(ch,{"status":"closed"});await self.archive(ch,actor,reason)
  await ch.delete(reason="Paradoxplus ticket archived and closed")
 @commands.Cog.listener()
 async def on_interaction(self,interaction):
  if interaction.type!=discord.InteractionType.component or not isinstance(interaction.data,dict):return
  cid=interaction.data.get("custom_id")
  if cid=="px_ticket_create":return
  if cid!="px_ticket_close" or not interaction.guild or not isinstance(interaction.channel,discord.TextChannel):return
  d=ticket_data(interaction.channel)
  if not d:return await interaction.response.send_message("Use this button inside a Paradoxplus ticket.",ephemeral=True)
  member=interaction.user if isinstance(interaction.user,discord.Member) else await interaction.guild.fetch_member(interaction.user.id)
  if str(member.id)!=d["ownerId"] and not self.staff(member,self.cfg(interaction.guild)):return await interaction.response.send_message("Only the ticket owner or staff can close it.",ephemeral=True)
  await interaction.response.defer(ephemeral=True)
  try:await self.close_ticket(interaction.channel,member.id,"Closed using the ticket close button.");await interaction.followup.send("Ticket closed and transcript archived.",ephemeral=True)
  except Exception:log.exception("Ticket close failed");await interaction.followup.send("Could not close ticket. Check permissions.",ephemeral=True)
 @commands.hybrid_group(name="ticket",description="Open and manage support tickets.",invoke_without_command=True)
 @commands.guild_only()
 async def ticket(self,ctx):await ctx.reply("Use ticket panel/setup/add/remove/claim/unclaim/rename/priority/info/close/reopen/transcript.",mention_author=False)
 @ticket.command(name="panel",description="Publish the dropdown ticket panel.")
 @app_commands.describe(channel="Destination channel",staff_role="Optional ticket staff role")
 async def panel(self,ctx,channel:discord.TextChannel|None=None,staff_role:discord.Role|None=None):
  if not (ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator or ctx.author.id==self.bot.owner_id):return await ctx.reply("Manage Server or Administrator required.",mention_author=False)
  target=channel or ctx.channel
  if not isinstance(target,discord.TextChannel):return await ctx.reply("Choose a text channel.",mention_author=False)
  cfg=self.cfg(ctx.guild);cfg["ticketPanelChannelId"]=str(target.id)
  if staff_role:cfg["ticketStaffRoleId"]=str(staff_role.id)
  await self.bot.save_database();await target.send(embed=panel_embed(ctx.guild),view=TicketPanelView(self));await ctx.reply(f"Ticket panel published in {target.mention}.",mention_author=False)
 @ticket.command(name="setup",description="Configure ticket category and staff role.")
 async def setup(self,ctx,category:discord.CategoryChannel,staff_role:discord.Role|None=None):
  if not (ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator or ctx.author.id==self.bot.owner_id):return await ctx.reply("Administrator only.",mention_author=False)
  cfg=self.cfg(ctx.guild);cfg["ticketCategoryId"]=str(category.id)
  if staff_role:cfg["ticketStaffRoleId"]=str(staff_role.id)
  await self.bot.save_database();await ctx.reply("Ticket settings saved.",mention_author=False)
 def current(self,ctx):return ticket_data(ctx.channel) if isinstance(ctx.channel,discord.TextChannel) else None
 def staff_ok(self,ctx,d):return bool(d and self.staff(ctx.author,self.cfg(ctx.guild)))
 @ticket.command(name="add",description="Add a member to this ticket.")
 async def add(self,ctx,member:discord.Member):
  d=self.current(ctx)
  if not self.staff_ok(ctx,d):return await ctx.reply("Staff only, inside a ticket.",mention_author=False)
  await ctx.channel.set_permissions(member,view_channel=True,send_messages=True,read_message_history=True,attach_files=True,embed_links=True);await ctx.reply(f"Added {member.mention}.",mention_author=False)
 @ticket.command(name="remove",description="Remove a member from this ticket.")
 async def remove(self,ctx,member:discord.Member):
  d=self.current(ctx)
  if not self.staff_ok(ctx,d):return await ctx.reply("Staff only, inside a ticket.",mention_author=False)
  await ctx.channel.set_permissions(member,overwrite=None);await ctx.reply(f"Removed {member.mention}.",mention_author=False)
 @ticket.command(name="claim",description="Claim this ticket.")
 async def claim(self,ctx):
  d=self.current(ctx)
  if not self.staff_ok(ctx,d):return await ctx.reply("Staff only, inside a ticket.",mention_author=False)
  if d["claimedBy"] and d["claimedBy"]!=str(ctx.author.id):return await ctx.reply(f"Already claimed by <@{d['claimedBy']}>.",mention_author=False)
  await set_data(ctx.channel,{"claimedBy":str(ctx.author.id)});await ctx.reply("Ticket claimed.",mention_author=False)
 @ticket.command(name="unclaim",description="Release your claim.")
 async def unclaim(self,ctx):
  d=self.current(ctx)
  if not self.staff_ok(ctx,d):return await ctx.reply("Staff only, inside a ticket.",mention_author=False)
  if d["claimedBy"] and d["claimedBy"]!=str(ctx.author.id) and ctx.author.id!=self.bot.owner_id:return await ctx.reply("Only the claimant or owner can unclaim.",mention_author=False)
  await set_data(ctx.channel,{"claimedBy":None});await ctx.reply("Ticket unclaimed.",mention_author=False)
 @ticket.command(name="rename",description="Rename this ticket.")
 async def rename(self,ctx,*,name:str):
  d=self.current(ctx)
  if not self.staff_ok(ctx,d):return await ctx.reply("Staff only, inside a ticket.",mention_author=False)
  name=re.sub(r"[^a-z0-9-]","-",name.lower()).strip("-")[:90]
  if not name:return await ctx.reply("Invalid name.",mention_author=False)
  await ctx.channel.edit(name=name);await ctx.reply("Ticket renamed.",mention_author=False)
 @ticket.command(name="priority",description="Set ticket priority.")
 @app_commands.choices(level=[app_commands.Choice(name=x,value=x) for x in ("Low","Normal","High","Urgent")])
 async def priority(self,ctx,level:str):
  d=self.current(ctx)
  if not self.staff_ok(ctx,d):return await ctx.reply("Staff only, inside a ticket.",mention_author=False)
  if level not in ("Low","Normal","High","Urgent"):return await ctx.reply("Invalid priority.",mention_author=False)
  await set_data(ctx.channel,{"priority":level});await ctx.reply(f"Priority set to {level}.",mention_author=False)
 @ticket.command(name="info",description="Show ticket details.")
 async def info(self,ctx):
  d=self.current(ctx)
  if not d:return await ctx.reply("Not a Paradoxplus ticket.",mention_author=False)
  e=discord.Embed(title="Ticket details",colour=discord.Colour.dark_grey())
  e.add_field(name="Owner",value=f"<@{d['ownerId']}>").add_field(name="Status",value=d["status"]).add_field(name="Priority",value=d["priority"]).add_field(name="Claimed by",value=f"<@{d['claimedBy']}>" if d["claimedBy"] else "Unclaimed")
  await ctx.reply(embed=e,mention_author=False)
 @ticket.command(name="close",description="Close and archive this ticket.")
 async def close(self,ctx,*,reason:str="No reason provided"):
  d=self.current(ctx)
  if not d:return await ctx.reply("Not a Paradoxplus ticket.",mention_author=False)
  if str(ctx.author.id)!=d["ownerId"] and not self.staff(ctx.author,self.cfg(ctx.guild)):return await ctx.reply("Only owner or staff can close.",mention_author=False)
  await ctx.defer()
  try:await self.close_ticket(ctx.channel,ctx.author.id,reason);await ctx.send("Ticket closed and archived.")
  except Exception:log.exception("Ticket close failed");await ctx.send("Ticket close failed. Check permissions.")
 @ticket.command(name="reopen",description="Reopen a closed ticket.")
 async def reopen(self,ctx):
  d=self.current(ctx)
  if not d or not self.staff_ok(ctx,d):return await ctx.reply("Staff only, inside a ticket.",mention_author=False)
  await set_data(ctx.channel,{"status":"open"});owner=ctx.guild.get_member(int(d["ownerId"]))
  if owner:await ctx.channel.set_permissions(owner,view_channel=True,send_messages=True,read_message_history=True,attach_files=True,embed_links=True)
  await ctx.channel.edit(name=ctx.channel.name.removeprefix("closed-"));await ctx.reply("Ticket reopened.",mention_author=False)
 @ticket.command(name="transcript",description="Export ticket conversation.")
 async def transcript_cmd(self,ctx):
  d=self.current(ctx)
  if not d:return await ctx.reply("Not a Paradoxplus ticket.",mention_author=False)
  if str(ctx.author.id)!=d["ownerId"] and not self.staff(ctx.author,self.cfg(ctx.guild)):return await ctx.reply("Only owner or staff can export.",mention_author=False)
  data=await self.transcript(ctx.channel);await ctx.reply(file=discord.File(io.BytesIO(data.encode()),filename=f"paradoxplus-{ctx.channel.id}-transcript.txt"),mention_author=False)
 @commands.hybrid_command(name="ticket-panel",description="Publish the dropdown ticket panel.")
 @commands.guild_only()
 async def ticket_panel(self,ctx,channel:discord.TextChannel):
  if not (ctx.author.guild_permissions.manage_guild or ctx.author.guild_permissions.administrator or ctx.author.id==self.bot.owner_id):return await ctx.reply("Administrator only.",mention_author=False)
  await channel.send(embed=panel_embed(ctx.guild),view=TicketPanelView(self));await ctx.reply(f"Ticket panel published in {channel.mention}.",mention_author=False)

async def setup(bot):await bot.add_cog(Tickets(bot))
