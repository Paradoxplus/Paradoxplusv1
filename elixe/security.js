import {performance} from "node:perf_hooks";
import {recordDecisionLatency} from "./performance.js";
import {AuditLogEvent,EmbedBuilder,PermissionFlagsBits} from "discord.js";
import {getConfig,recordSecurityEvent,getGuildEntitlement} from "./storage.js";
const labels=new Map([[AuditLogEvent.ChannelDelete,"channel deletion"],[AuditLogEvent.ChannelCreate,"channel creation"],[AuditLogEvent.ChannelUpdate,"channel update"],[AuditLogEvent.ChannelOverwriteCreate,"channel permission overwrite created"],[AuditLogEvent.ChannelOverwriteUpdate,"channel permission overwrite updated"],[AuditLogEvent.ChannelOverwriteDelete,"channel permission overwrite deleted"],[AuditLogEvent.RoleDelete,"role deletion"],[AuditLogEvent.RoleCreate,"role creation"],[AuditLogEvent.RoleUpdate,"role update"],[AuditLogEvent.MemberBanAdd,"member ban"],[AuditLogEvent.MemberKick,"member kick"],[AuditLogEvent.WebhookCreate,"webhook creation"],[AuditLogEvent.WebhookDelete,"webhook deletion"],[AuditLogEvent.BotAdd,"bot addition"],[AuditLogEvent.MemberRoleUpdate,"member role update"],[AuditLogEvent.MemberPrune,"member prune"]]);
const destructive=new Set([AuditLogEvent.ChannelDelete,AuditLogEvent.RoleDelete,AuditLogEvent.MemberBanAdd,AuditLogEvent.MemberKick,AuditLogEvent.WebhookDelete,AuditLogEvent.MemberPrune,AuditLogEvent.ChannelOverwriteUpdate,AuditLogEvent.ChannelOverwriteDelete]);
const events=new Map(), seen=new Map(), joins=new Map();
function count(map,key,now,ms){const a=(map.get(key)??[]).filter(t=>now-t<ms);a.push(now);map.set(key,a);return a.length;}
async function alert(guild,c,title,body,color=0x8b5cf6,meta={}){
 await recordSecurityEvent(guild.id,{kind:meta.kind||"security_alert",severity:meta.severity||"warning",title,summary:body,actorId:meta.actorId,targetId:meta.targetId}).catch(error=>console.error("[Elixe event storage]",error.message));
 if(!c.logChannelId)return;
 const ch=await guild.channels.fetch(c.logChannelId).catch(()=>null);
 if(!ch?.isTextBased()||!ch.permissionsFor(guild.members.me)?.has(PermissionFlagsBits.SendMessages|PermissionFlagsBits.EmbedLinks))return;
 const embed=new EmbedBuilder().setColor(color).setAuthor({name:"Elixe • Antinuke",iconURL:guild.client.user.displayAvatarURL()}).setTitle(title).setDescription(body.slice(0,3500)).setFooter({text:"Review Discord audit logs; detection is not proof of intent."}).setTimestamp();
 await ch.send({embeds:[embed],allowedMentions:{parse:[]}}).catch(e=>console.error("[alert]",e.message));
}
export async function onAudit(entry){
 const startedAt=performance.now();
 const g=entry.guild;if(!g||!labels.has(entry.action))return;
 const now=Date.now();if(seen.has(entry.id))return;seen.set(entry.id,now);
 if(seen.size>2000)for(const [k,t] of seen)if(now-t>60000)seen.delete(k);
 const entitlement=await getGuildEntitlement(g.id);if(!entitlement.active)return;
 const c=await getConfig(g.id),actor=entry.executorId;
 const isDestructive=destructive.has(entry.action);
 if(isDestructive?c.modules?.antiNuke===false:c.modules?.auditMonitoring===false)return;
 if(!actor){recordDecisionLatency(performance.now()-startedAt);await alert(g,c,"Unattributed security event",`Discord recorded **${labels.get(entry.action)}**, but actor attribution was unavailable. No punitive action was taken.`,0xf59e0b,{kind:"unattributed_audit_event",severity:"warning",targetId:entry.targetId});return;}
 if(c.trustedUserIds.includes(actor))return;

 const n=count(events,`${g.id}:${actor}`,now,c.thresholds.seconds*1000);
 const detail=[`**Action:** ${labels.get(entry.action)}`,`**Actor:** <@${actor}> (${actor})`,`**Target ID:** ${entry.targetId??"Unavailable"}`,`**Recent actions:** ${n} in ${c.thresholds.seconds}s`,`**Audit entry:** ${entry.id}`].join("\n");
 recordDecisionLatency(performance.now()-startedAt);
 if(destructive.has(entry.action)||n>=c.thresholds.actions)await alert(g,c,n>=c.thresholds.actions?"Suspicious action burst":"Untrusted destructive action",detail,0xef4444,{kind:n>=c.thresholds.actions?"action_burst":"destructive_action",severity:"critical",actorId:actor,targetId:entry.targetId});
}
export async function onJoin(member){
 const startedAt=performance.now();
 const entitlement=await getGuildEntitlement(member.guild.id);if(!entitlement.active)return;
 const c=await getConfig(member.guild.id),n=count(joins,member.guild.id,Date.now(),c.thresholds.joinSeconds*1000);
 recordDecisionLatency(performance.now()-startedAt);
 if(c.modules?.joinProtection!==false&&n===c.thresholds.joins)await alert(member.guild,c,"Possible join raid",`**${n} members** joined within ${c.thresholds.joinSeconds}s. Staff review recommended; Elixe will not auto-ban.`,0xf59e0b,{kind:"join_spike",severity:"warning"});
}
export async function onSelfUpdate(oldM,newM){
 const startedAt=performance.now();
 if(newM.id!==newM.client.user.id)return;
 const bits=[PermissionFlagsBits.ViewAuditLog,PermissionFlagsBits.ManageGuild,PermissionFlagsBits.ManageChannels,PermissionFlagsBits.ManageRoles];
 const lost=bits.filter(p=>oldM.permissions.has(p)&&!newM.permissions.has(p));if(!lost.length)return;
 const entitlement=await getGuildEntitlement(newM.guild.id);if(!entitlement.active)return;
 const c=await getConfig(newM.guild.id);if(c.modules?.auditMonitoring===false)return;recordDecisionLatency(performance.now()-startedAt);await alert(newM.guild,c,"Elixe protection weakened",`Elixe lost key permissions (${lost.map(String).join(", ")}). Restore role permissions and hierarchy.`,0xef4444,{kind:"bot_permissions_lost",severity:"critical"});
}
