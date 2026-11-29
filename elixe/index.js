import "dotenv/config";
import {Client,GatewayIntentBits,Partials,Events,PermissionFlagsBits,EmbedBuilder,ChannelType} from "discord.js";
import {initStore,getConfig,saveConfig,closeStore,getGuildEntitlement} from "./storage.js";
import {onAudit,onJoin,onSelfUpdate} from "./security.js";
import {getPerformanceSnapshot} from "./performance.js";
if(!process.env.DISCORD_TOKEN)throw new Error("DISCORD_TOKEN missing");
const client=new Client({intents:[GatewayIntentBits.Guilds,GatewayIntentBits.GuildMembers,GatewayIntentBits.GuildModeration],partials:[Partials.GuildMember]});
const wait=ms=>new Promise(r=>setTimeout(r,ms));
const authorized=i=>i.guild&&(i.guild.ownerId===i.user.id||i.memberPermissions?.has(PermissionFlagsBits.ManageGuild));
async function lockdown(g,c){
 if(!g.members.me?.permissions.has(PermissionFlagsBits.ManageChannels))throw Error("Elixe needs Manage Channels.");
 const changed=[];
 const channels=await g.channels.fetch();
 for(const ch of channels.values()){
  if(!ch?.isTextBased()||ch.isThread()||[ChannelType.GuildVoice,ChannelType.GuildStageVoice].includes(ch.type))continue;
  const prior=ch.permissionOverwrites.cache.get(g.roles.everyone.id);
  const previous=prior?.deny.has(PermissionFlagsBits.SendMessages)?"deny":prior?.allow.has(PermissionFlagsBits.SendMessages)?"allow":"neutral";
  if(previous==="deny")continue;
  try{await ch.permissionOverwrites.edit(g.roles.everyone,{SendMessages:false},"Elixe emergency lockdown");changed.push({channelId:ch.id,previous});await wait(250);}catch(e){console.error("[lockdown]",ch.id,e.message);}
 }
 c.lockdownSnapshots=changed;c.lockdownActive=true;await saveConfig(g.id,c);return changed.length;
}
async function unlock(g,c){
 if(!g.members.me?.permissions.has(PermissionFlagsBits.ManageChannels))throw Error("Elixe needs Manage Channels.");
 let n=0;
 for(const item of c.lockdownSnapshots??[]){const ch=await g.channels.fetch(item.channelId).catch(()=>null);if(!ch)continue;const restore=item.previous==="allow"?true:item.previous==="deny"?false:null;try{await ch.permissionOverwrites.edit(g.roles.everyone,{SendMessages:restore},"Elixe lockdown release");n++;await wait(250);}catch(e){console.error("[unlock]",item.channelId,e.message);}}
 c.lockdownSnapshots=[];c.lockdownActive=false;await saveConfig(g.id,c);return n;
}
client.once(Events.ClientReady,c=>console.log(`[Elixe • Antinuke] Ready as ${c.user.tag}`));
client.on(Events.GuildAuditLogEntryCreate,e=>onAudit(e).catch(x=>console.error("[audit]",x)));
client.on(Events.GuildMemberAdd,m=>onJoin(m).catch(x=>console.error("[join]",x)));
client.on(Events.GuildMemberUpdate,(a,b)=>onSelfUpdate(a,b).catch(x=>console.error("[self-protection]",x)));
client.on(Events.InteractionCreate,async i=>{
 if(!i.isChatInputCommand()||i.commandName!=="shield")return;
 if(!authorized(i))return i.reply({content:"You need Manage Server; only the server owner or authorized managers can configure Elixe.",ephemeral:true});
 const entitlement=await getGuildEntitlement(i.guildId);
 if(!entitlement.active)return i.reply({content:"This server has no active Elixe subscription. Redeem a code with ?redeem CODE to unlock protection and settings.",ephemeral:true});
 await i.deferReply({ephemeral:true});
 try{
  const c=await getConfig(i.guildId),s=i.options.getSubcommand();
  if(s==="status"){
   const me=i.guild.members.me, embed=new EmbedBuilder().setColor(0x8b5cf6).setTitle("Elixe • Antinuke — Status").addFields(
    {name:"Alert channel",value:c.logChannelId?`<#${c.logChannelId}>`:"Not configured",inline:true},
    {name:"Trusted users",value:String(c.trustedUserIds.length),inline:true},
    {name:"Burst threshold",value:`${c.thresholds.actions} / ${c.thresholds.seconds}s`,inline:true},
    {name:"View Audit Log",value:me.permissions.has(PermissionFlagsBits.ViewAuditLog)?"Ready":"Missing",inline:true},
    {name:"Manage Channels",value:me.permissions.has(PermissionFlagsBits.ManageChannels)?"Ready":"Missing",inline:true},
    {name:"Automatic punishment",value:"Disabled — alert-first",inline:false},
    {name:"FastResponse decision latency",value:(()=>{const p=getPerformanceSnapshot();return p.sampleCount?`p50 ${p.p50Ms}ms • p95 ${p.p95Ms}ms • p99 ${p.p99Ms}ms\\n≤50ms: ${p.within50MsPercent}% (${p.sampleCount} samples)`:"Collecting samples — no events measured yet."})(),inline:false}).setTimestamp();
   return i.editReply({embeds:[embed]});
  }
  if(s==="logs"){const ch=i.options.getChannel("channel",true);if(!ch.permissionsFor(i.guild.members.me)?.has(PermissionFlagsBits.SendMessages|PermissionFlagsBits.EmbedLinks))throw Error("Elixe cannot send embeds there.");c.logChannelId=ch.id;await saveConfig(i.guildId,c);return i.editReply(`Alerts configured for ${ch}.`);}
  if(s==="trust-add"||s==="trust-remove"){const u=i.options.getUser("user",true);if(u.id===client.user.id)throw Error("Cannot trust itself.");c.trustedUserIds=s==="trust-add"?[...new Set([...c.trustedUserIds,u.id])]:c.trustedUserIds.filter(x=>x!==u.id);await saveConfig(i.guildId,c);return i.editReply(s==="trust-add"?`Trusted <@${u.id}>.`:`Removed <@${u.id}> from trusted users.`);}
  if(s==="trust-list")return i.editReply(c.trustedUserIds.length?c.trustedUserIds.map(x=>`• <@${x}> — \`${x}\``).join("\n"):"Trusted list is empty.");
  if(s==="threshold"){c.thresholds.actions=i.options.getInteger("count",true);await saveConfig(i.guildId,c);return i.editReply(`Alert threshold: ${c.thresholds.actions} actions in 12 seconds.`);}
  if(s==="lockdown"){if(c.lockdownActive)return i.editReply("A lockdown is already recorded.");const n=await lockdown(i.guild,c);return i.editReply(`Lockdown applied to ${n} text channels. Use /shield unlock after reviewing the incident.`);}
  if(s==="unlock"){if(!c.lockdownActive)return i.editReply("No Elixe-managed lockdown is recorded.");const n=await unlock(i.guild,c);return i.editReply(`Cleared Elixe-managed restrictions from ${n} channels.`);}
 }catch(e){console.error("[shield-command]",e);return i.editReply({content:`Operation failed safely: ${e.message}`});}
});
client.on("error",e=>console.error("[discord]",e));
process.on("unhandledRejection",e=>console.error("[unhandled]",e));
await initStore();
await client.login(process.env.DISCORD_TOKEN);
async function shutdown(){client.destroy();await closeStore().catch(()=>{});process.exit(0);}
process.once("SIGINT",shutdown);process.once("SIGTERM",shutdown);
