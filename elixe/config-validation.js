import {PermissionFlagsBits} from "discord.js";
const snowflake=value=>/^[0-9]{17,20}$/.test(String(value??""));
const ranges={actions:[2,10],seconds:[5,60],joins:[3,30],joinSeconds:[5,60]};
export async function validateCustomerConfig(input,existing,guild){
 if(!input||typeof input!=="object"||Array.isArray(input))throw Error("Configuration must be an object.");
 const allowed=new Set(["modules","logChannelId","trustedUserIds","thresholds"]);
 for(const key of Object.keys(input))if(!allowed.has(key))throw Error("Unsupported configuration field: "+key);
 const next={...existing,modules:{...(existing.modules||{})},thresholds:{...(existing.thresholds||{})}};
 if(Object.hasOwn(input,"modules")){
  if(!input.modules||typeof input.modules!=="object"||Array.isArray(input.modules))throw Error("Protection modules must be an object.");
  for(const [key,value] of Object.entries(input.modules)){
   if(!["antiNuke","joinProtection","auditMonitoring"].includes(key)||typeof value!=="boolean")throw Error("Invalid protection module setting.");
   next.modules[key]=value;
  }
 }
 if(Object.hasOwn(input,"logChannelId")){
  const id=input.logChannelId;
  if(id!==null&&!snowflake(id))throw Error("Invalid alert channel.");
  if(id!==null){
   const channel=guild.channels.cache.get(id)||await guild.channels.fetch(id).catch(()=>null);
   const me=guild.members.me||await guild.members.fetchMe().catch(()=>null);
   if(!channel||channel.guildId!==guild.id||!channel.isTextBased()||channel.isThread())throw Error("Choose a text channel in this server.");
   if(!me||!channel.permissionsFor(me)?.has([PermissionFlagsBits.SendMessages,PermissionFlagsBits.EmbedLinks]))throw Error("Elixe needs Send Messages and Embed Links in the alert channel.");
  }
  next.logChannelId=id;
 }
 if(Object.hasOwn(input,"trustedUserIds")){
  if(!Array.isArray(input.trustedUserIds)||input.trustedUserIds.length>100||input.trustedUserIds.some(id=>!snowflake(id)))throw Error("Trusted users must contain up to 100 valid Discord user IDs.");
  next.trustedUserIds=[...new Set(input.trustedUserIds)];
 }
 if(Object.hasOwn(input,"thresholds")){
  if(!input.thresholds||typeof input.thresholds!=="object"||Array.isArray(input.thresholds))throw Error("Thresholds must be an object.");
  for(const [key,value] of Object.entries(input.thresholds)){
   if(!Object.hasOwn(ranges,key))throw Error("Unsupported threshold: "+key);
   const [min,max]=ranges[key];
   if(!Number.isInteger(value)||value<min||value>max)throw Error(key+" must be a whole number from "+min+" to "+max+".");
   next.thresholds[key]=value;
  }
 }
 return next;
}
