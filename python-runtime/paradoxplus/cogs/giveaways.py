"""Persistent button-entry giveaways with restart-safe expiry."""
from __future__ import annotations
import logging, re, secrets, time
import discord
from discord import app_commands
from discord.ext import commands, tasks

log = logging.getLogger("paradoxplus.giveaways")

def duration_ms(value: str):
    m = re.fullmatch(r"(\d+)(m|h|d)", value.strip().lower())
    if not m: return None
    n = int(m.group(1)) * {"m":60000,"h":3600000,"d":86400000}[m.group(2)]
    return n if 60000 <= n <= 30*86400000 else None

def embed_for(item, bot):
    ended = bool(item.get("endedAt"))
    winners = item.get("winners", [])
    desc = (item.get("description","") + "\n\n" if item.get("description") else "")
    desc += "**Giveaway ended**" if ended else "**Press the button below to enter!**"
    desc += f"\n\n**Hosted by:** <@{item['hostId']}>\n**Winners:** {item['winnerCount']}\n**Entries:** {len(item.get('entries',[]))}"
    desc += "\n**Winner(s):** " + (", ".join(f"<@{x}>" for x in winners) if winners else "No valid entries") if ended else f"\n**Ends:** <t:{int(item['endsAt']//1000)}:R>"
    desc += f"\n\n**Giveaway ID:** {item['messageId']}"
    e = discord.Embed(title=("🏁 " if ended else "🎉 ")+item["prize"], description=desc, colour=discord.Colour.dark_grey())
    if bot.user: e.set_author(name="PARADOXPLUS • GIVEAWAY", icon_url=bot.user.display_avatar.url)
    e.set_footer(text="Paradoxplus Giveaway Manager • Fair random draw")
    return e

class GiveawayView(discord.ui.View):
    def __init__(self, message_id, ended=False):
        super().__init__(timeout=None)
        self.add_item(discord.ui.Button(label="Giveaway Ended" if ended else "Enter Giveaway",
            emoji="🏁" if ended else "🎉", style=discord.ButtonStyle.secondary if ended else discord.ButtonStyle.success,
            custom_id="px_giveaway_enter:"+str(message_id), disabled=ended))

class Giveaways(commands.Cog):
    def __init__(self, bot):
        self.bot=bot
        self.expiry.start()
    def cog_unload(self): self.expiry.cancel()
    def cfg(self,gid):
        c=self.bot.database.setdefault("guilds",{}).setdefault(str(gid),{})
        if not isinstance(c.get("giveaways"),list): c["giveaways"]=[]
        return c
    def allowed(self,ctx):
        p=ctx.author.guild_permissions
        return bool((self.bot.owner_id and ctx.author.id==self.bot.owner_id) or p.administrator or p.manage_guild or p.manage_messages)
    async def finish(self,guild,item,reroll=False):
        channel=guild.get_channel(int(item["channelId"]))
        if not isinstance(channel,discord.TextChannel): raise RuntimeError("Giveaway channel is unavailable.")
        message=await channel.fetch_message(int(item["messageId"]))
        entries=list(dict.fromkeys(str(x) for x in item.get("entries",[]) if x))
        excluded=set((item.get("previousWinners",[])+item.get("winners",[]))) if reroll else set()
        pool=[x for x in entries if x not in excluded]
        item["previousWinners"]=list(dict.fromkeys(item.get("previousWinners",[])+(item.get("winners",[]) if reroll else [])))
        winners=[]
        while pool and len(winners)<int(item.get("winnerCount",1)): winners.append(pool.pop(secrets.randbelow(len(pool))))
        item["winners"]=winners
        if not reroll: item["endedAt"]=int(time.time()*1000)
        await self.bot.save_database()
        await message.edit(embed=embed_for(item,self.bot),view=GiveawayView(item["messageId"],not reroll or bool(item.get("endedAt"))))
        text=("🔄 Giveaway rerolled! " if reroll else "🎉 Giveaway ended! ")+", ".join("<@"+x+">" for x in winners)+" won "+item["prize"] if winners else ("No new eligible entrants." if reroll else "No valid entries.")
        await channel.send(text,allowed_mentions=discord.AllowedMentions(users=[discord.Object(id=int(x)) for x in winners]))
        return winners
    @tasks.loop(seconds=30)
    async def expiry(self):
        for guild in self.bot.guilds:
            for item in list(self.cfg(guild.id)["giveaways"]):
                if not item.get("endedAt") and int(item.get("endsAt",0))<=int(time.time()*1000):
                    try: await self.finish(guild,item)
                    except Exception: log.exception("Automatic giveaway ending failed: %s",item.get("messageId"))
    @expiry.before_loop
    async def before_expiry(self): await self.bot.wait_until_ready()
    @commands.hybrid_group(name="giveaway",description="Create and manage giveaways.",invoke_without_command=True)
    @commands.guild_only()
    async def giveaway(self,ctx): await ctx.reply("Use giveaway create/list/end/reroll.",mention_author=False)
    @giveaway.command(name="create",description="Create a button-entry giveaway.")
    @app_commands.describe(prize="Prize",duration="Duration such as 30m, 2h or 1d",winners="Winner count",channel="Announcement channel",description="Optional details")
    async def create(self,ctx:commands.Context,prize:str,duration:str,winners:app_commands.Range[int,1,20]=1,channel:discord.TextChannel|None=None,*,description:str=""):
        if not self.allowed(ctx): return await ctx.reply("You need Manage Messages, Manage Server, or Administrator.",mention_author=False)
        ms=duration_ms(duration)
        if not ms: return await ctx.reply("Duration must be 1 minute–30 days (30m, 2h, 1d).",mention_author=False)
        target=channel or ctx.channel
        if not isinstance(target,discord.TextChannel) or target.guild.id!=ctx.guild.id: return await ctx.reply("Choose a text channel in this server.",mention_author=False)
        me=ctx.guild.me
        if not me or not target.permissions_for(me).send_messages or not target.permissions_for(me).embed_links: return await ctx.reply("I need Send Messages and Embed Links.",mention_author=False)
        cfg=self.cfg(ctx.guild.id)
        if sum(not x.get("endedAt") for x in cfg["giveaways"])>=20: return await ctx.reply("This server already has 20 active giveaways.",mention_author=False)
        if not prize.strip() or len(prize)>100 or len(description)>1000: return await ctx.reply("Prize must be 1–100 characters; description max 1,000.",mention_author=False)
        await ctx.defer()
        now=int(time.time()*1000)
        item={"messageId":"pending","channelId":str(target.id),"hostId":str(ctx.author.id),"prize":prize.strip(),"description":description.strip(),"winnerCount":winners,"endsAt":now+ms,"createdAt":now,"entries":[],"winners":[],"previousWinners":[],"endedAt":None}
        msg=await target.send(embed=embed_for(item,self.bot),view=GiveawayView("pending"))
        item["messageId"]=str(msg.id)
        await msg.edit(embed=embed_for(item,self.bot),view=GiveawayView(msg.id))
        cfg["giveaways"].append(item); await self.bot.save_database()
        await ctx.reply(f"Giveaway created in {target.mention}. ID: {msg.id}",mention_author=False)
    @giveaway.command(name="list",description="List recent giveaways.")
    async def list_items(self,ctx):
        rows=list(reversed(self.cfg(ctx.guild.id)["giveaways"][-10:]))
        if not rows: return await ctx.reply("No giveaways yet.",mention_author=False)
        await ctx.reply("\n".join(f"{'Ended' if x.get('endedAt') else 'Active'} • {x['prize']} • {len(x.get('entries',[]))} entries • {x['messageId']}" for x in rows),mention_author=False,allowed_mentions=discord.AllowedMentions.none())
    async def manage(self,ctx,gid,reroll):
        if not self.allowed(ctx): return await ctx.reply("You need Manage Messages, Manage Server, or Administrator.",mention_author=False)
        item=next((x for x in self.cfg(ctx.guild.id)["giveaways"] if str(x.get("messageId"))==gid),None)
        if not item: return await ctx.reply("Giveaway not found.",mention_author=False)
        if reroll and not item.get("endedAt"): return await ctx.reply("End it before rerolling.",mention_author=False)
        if not reroll and item.get("endedAt"): return await ctx.reply("Already ended.",mention_author=False)
        await ctx.defer()
        try:
            w=await self.finish(ctx.guild,item,reroll)
            await ctx.reply(("New winners: " if reroll else "Winners: ")+(", ".join("<@"+x+">" for x in w) if w else "No eligible entrants."),mention_author=False)
        except Exception as e: await ctx.reply("Giveaway action failed: "+str(e)[:200],mention_author=False)
    @giveaway.command(name="end",description="End a giveaway.")
    async def end(self,ctx,giveaway_id:str): await self.manage(ctx,giveaway_id,False)
    @giveaway.command(name="reroll",description="Reroll without previous winners.")
    async def reroll(self,ctx,giveaway_id:str): await self.manage(ctx,giveaway_id,True)
    @commands.Cog.listener()
    async def on_interaction(self,interaction:discord.Interaction):
        data=interaction.data or {}; custom=data.get("custom_id","") if isinstance(data,dict) else ""
        if not interaction.guild or not custom.startswith("px_giveaway_enter:"): return
        gid=custom.split(":",1)[1]
        item=next((x for x in self.cfg(interaction.guild.id)["giveaways"] if str(x.get("messageId"))==gid),None)
        if not item or item.get("endedAt") or int(time.time()*1000)>=int(item.get("endsAt",0)):
            return await interaction.response.send_message("This giveaway has ended or is unavailable.",ephemeral=True)
        entries=item.setdefault("entries",[])
        if str(interaction.user.id) in entries: return await interaction.response.send_message("You're already entered!",ephemeral=True)
        entries.append(str(interaction.user.id)); await self.bot.save_database()
        try: await interaction.message.edit(embed=embed_for(item,self.bot),view=GiveawayView(gid))
        except discord.HTTPException: log.exception("Could not refresh giveaway entry count")
        await interaction.response.send_message("You're entered in "+item["prize"]+". Good luck!",ephemeral=True)

async def setup(bot): await bot.add_cog(Giveaways(bot))
