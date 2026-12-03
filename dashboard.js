import http from "node:http";
import { PermissionFlagsBits } from "discord.js";
import crypto from "node:crypto";
import fs from "node:fs/promises";
import { createReadStream } from "node:fs";
import path from "node:path";
import { createCustomerPortal } from "./elixe/customer-portal.js";
import { redeemSubscriptionCode } from "./elixe/storage.js";
const htmlPath = path.join(process.cwd(), "dashboard", "index.html");
const publicHtmlPath = path.join(process.cwd(), "dashboard", "public.html");
const json = (res,status,data) => { res.writeHead(status,{"content-type":"application/json; charset=utf-8","cache-control":"no-store"}); res.end(JSON.stringify(data)); };
const cookies = h => Object.fromEntries((h||"").split(";").map(x=>x.trim().split(/=(.*)/s).slice(0,2)).filter(x=>x.length===2));
const equal = (a,b) => { const x=Buffer.from(a),y=Buffer.from(b); return x.length===y.length && crypto.timingSafeEqual(x,y); };
export function startDashboard({client,getGuildConfig,saveDatabase,getReliability}) {
 const password=process.env.DASHBOARD_PASSWORD, secret=process.env.DASHBOARD_SESSION_SECRET, guildId=process.env.DASHBOARD_GUILD_ID;
 const dashboardEnabled=Boolean(password&&password.length>=16&&secret&&secret.length>=32&&/^\d{17,20}$/.test(guildId||""));
 if(!dashboardEnabled) console.warn("Dashboard login/API disabled: set DASHBOARD_PASSWORD (16+ chars), DASHBOARD_SESSION_SECRET (32+ chars), and DASHBOARD_GUILD_ID. Linked-role endpoints can still run.");
 const sessionSecret=secret||process.env.LINKED_ROLE_STATE_SECRET||process.env.DISCORD_CLIENT_SECRET||crypto.randomBytes(32).toString("hex");
 const sign=v=>crypto.createHmac("sha256",sessionSecret).update(v).digest("base64url");
 const pack=v=>{const b=Buffer.from(JSON.stringify(v)).toString("base64url");return b+"."+sign(b);};
 const unpack=v=>{if(!v)return null;const [b,s]=v.split(".");if(!b||!s||!equal(s,sign(b)))return null;try{const x=JSON.parse(Buffer.from(b,"base64url").toString());return x.admin===true&&x.expiresAt>Date.now()?x:null;}catch{return null;}};
 const body=req=>new Promise((resolve,reject)=>{let raw="";req.on("data",c=>{raw+=c;if(raw.length>20000){reject(Error("Request too large"));req.destroy();}});req.on("end",()=>{try{resolve(raw?JSON.parse(raw):{});}catch{reject(Error("Invalid JSON"));}});});
 const roleReorderSecret=process.env.DASHBOARD_SESSION_SECRET||process.env.LINKED_ROLE_STATE_SECRET||process.env.DISCORD_CLIENT_SECRET;
 const roleReorderSign=value=>crypto.createHmac("sha256",roleReorderSecret||"disabled").update(value).digest("base64url");
 const readRoleReorderToken=token=>{
  if(!roleReorderSecret||typeof token!=="string")return null;
  const dot=token.lastIndexOf(".");if(dot<1)return null;
  const payload=token.slice(0,dot),signature=token.slice(dot+1);
  if(!equal(signature,roleReorderSign(payload)))return null;
  try{const data=JSON.parse(Buffer.from(payload,"base64url").toString("utf8"));return /^\d{17,20}$/.test(data.guildId||"")&&/^\d{17,20}$/.test(data.userId||"")&&data.expiresAt>Date.now()?data:null;}catch{return null;}
 };
 const createRoleReorderUrl=(guildId,userId)=>{
  if(!roleReorderSecret)return null;
  const payload=Buffer.from(JSON.stringify({guildId,userId,expiresAt:Date.now()+10*60*1000})).toString("base64url");
  const token=payload+"."+roleReorderSign(payload);
  const base=(process.env.DASHBOARD_URL||"https://paradoxplusv1-production.up.railway.app").replace(/\/+$/,"");
  return base+"/roles-reorder?token="+encodeURIComponent(token);
 };
 const attempts=new Map();
 const linkedRoleClientId=()=>process.env.DISCORD_CLIENT_ID||process.env.CLIENT_ID||client.application?.id;
 const linkedRoleClientSecret=process.env.DISCORD_CLIENT_SECRET;
 const linkedRoleRedirectUri=process.env.DISCORD_REDIRECT_URI||((process.env.DASHBOARD_URL||"https://paradoxplusv1-production.up.railway.app").replace(/\/+$/,"")+"/linked-role/callback");
 const linkedRoleStateSecret=process.env.LINKED_ROLE_STATE_SECRET||linkedRoleClientSecret||sessionSecret;
 const linkedRoleSign=value=>crypto.createHmac("sha256",linkedRoleStateSecret).update(value).digest("base64url");
 const linkedRolePage=(res,status,title,message,headers={})=>{res.writeHead(status,{"content-type":"text/html; charset=utf-8","cache-control":"no-store","x-content-type-options":"nosniff",...headers});res.end("<!doctype html><html><head><meta charset=\"utf-8\"><meta name=\"viewport\" content=\"width=device-width,initial-scale=1\"><title>"+title+"</title></head><body style=\"margin:0;background:#101114;color:#f5f5f5;font:16px system-ui;display:grid;min-height:100vh;place-items:center\"><main style=\"max-width:520px;padding:32px;text-align:center\"><h1>"+title+"</h1><p>"+message+"</p><p style=\"color:#999\">You can close this tab and return to Discord.</p></main></body></html>");};
 if(process.env.DISCORD_TOKEN){
  const register=async readyClient=>{
   const appId=linkedRoleClientId();
   if(!appId){console.warn("[LinkedRoles] Missing CLIENT_ID/DISCORD_CLIENT_ID; metadata registration skipped.");return;}
   try{
    const response=await fetch("https://discord.com/api/v10/applications/"+appId+"/role-connections/metadata",{method:"PUT",headers:{Authorization:"Bot "+process.env.DISCORD_TOKEN,"Content-Type":"application/json"},body:JSON.stringify([{type:7,key:"elixe_owner",name:"Elixe Owner",description:"Only the designated Elixe owner account qualifies for this linked role."}])});
    if(!response.ok){const detail=(await response.text()).slice(0,500);console.error("[LinkedRoles] Metadata registration failed:",response.status,detail);return;}
    console.log("[LinkedRoles] Registered Elixe Owner linked-role metadata.");
   }catch(error){console.error("[LinkedRoles] Metadata registration error:",error);}
  };
  if(client.isReady()) void register(client); else client.once("clientReady",readyClient=>void register(readyClient));
 }
 const customerPortal=createCustomerPortal({client});
 void customerPortal.init().then(()=>console.log("[Elixe Portal] Customer auth and billing schema ready.")).catch(error=>console.error("[Elixe Portal] Initialization failed:",error));
 const redeemHandler=async message=>{
  if(!message.guild||message.author?.bot)return;
  const content=String(message.content||"").trim();
  if(!/^\?redeem(?:\s|$)/i.test(content))return;
  const respond=text=>message.channel.send({content:String(text||"Could not process that redemption request."),allowedMentions:{parse:[]}})
   .catch(error=>{console.error("[Elixe redeem] Could not send response:",error?.code,error?.message);return null;});
  const match=content.match(/^\?redeem(?:\s+code)?(?:\s+"?([A-Za-z0-9-]+)"?)?\s*$/i);
  if(!match?.[1])return respond("Usage: `?redeem CODE` or `?redeem code \"CODE\"`");
  if(message.guild.ownerId!==message.author.id&&!message.member?.permissions?.has(PermissionFlagsBits.ManageGuild))return respond("Only the server owner or someone with Manage Server can redeem a code here.");
  try{
   const result=await redeemSubscriptionCode({code:match[1],userId:message.author.id,guildId:message.guild.id});
   const plan=String(result.plan||"active").charAt(0).toUpperCase()+String(result.plan||"active").slice(1);
   const expiry=result.expiresAt?"Expires <t:"+Math.floor(new Date(result.expiresAt).getTime()/1000)+":F>.":"Lifetime access.";
   return respond("Code redeemed. **"+plan+"** is now active for this server. "+expiry);
  }catch(error){
   console.error("[Elixe redeem] Redemption failed:",error?.message||error);
   return respond(String(error.message||"Could not redeem that code.").slice(0,300));
  }
 };
 client.on("messageCreate",redeemHandler);

 const server=http.createServer(async(req,res)=>{
  try {
   // Browser dashboard mutations must originate from this exact HTTPS host.
   // Customer-portal routes apply the same check in their own handler.
   if(req.method==="POST"){
    const origin=req.headers.origin,host=req.headers.host;
    if(!origin||!host)return json(res,403,{error:"A same-origin request is required."});
    try{
     const parsed=new URL(origin),forwarded=String(req.headers["x-forwarded-proto"]||"https").split(",")[0].trim();
     if(parsed.host!==host||parsed.protocol!==forwarded+":")return json(res,403,{error:"Invalid request origin."});
    }catch{return json(res,403,{error:"Invalid request origin."});}
   }
   const url=new URL(req.url,"http://localhost"), cookie=cookies(req.headers.cookie);
   if(await customerPortal.handle(req,res,url))return;
   if(req.method==="GET"&&url.pathname==="/admin"){
    const page=await fs.readFile(path.join(process.cwd(),"dashboard","admin.html"));
    res.writeHead(200,{"content-type":"text/html; charset=utf-8","cache-control":"no-store","x-content-type-options":"nosniff"});return res.end(page);
   }
   if(req.method==="GET"&&url.pathname==="/app"){
    const page=await fs.readFile(path.join(process.cwd(),"dashboard","app.html"));
    res.writeHead(200,{"content-type":"text/html; charset=utf-8","cache-control":"no-store","x-content-type-options":"nosniff"});return res.end(page);
   }
   if(req.method==="GET"&&url.pathname==="/linked-role"){
    const appId=linkedRoleClientId();
    if(!appId||!linkedRoleClientSecret||!linkedRoleRedirectUri||!linkedRoleStateSecret)return linkedRolePage(res,503,"Elixe linking unavailable","The linked-role OAuth settings are incomplete. Ask the server administrator to configure the application.");
    const nonce=crypto.randomBytes(24).toString("hex"),issuedAt=Date.now(),payload=Buffer.from(JSON.stringify({nonce,issuedAt})).toString("base64url"),state=payload+"."+linkedRoleSign(payload);
    res.writeHead(302,{"location":"https://discord.com/oauth2/authorize?"+new URLSearchParams({client_id:appId,redirect_uri:linkedRoleRedirectUri,response_type:"code",scope:"identify role_connections.write",state,prompt:"consent"}).toString(),"set-cookie":"elixe_lr_state="+nonce+"; HttpOnly; Secure; SameSite=Lax; Path=/linked-role; Max-Age=600","cache-control":"no-store"});return res.end();
   }
   if(req.method==="GET"&&url.pathname==="/linked-role/callback"){
    const clearCookie="elixe_lr_state=; HttpOnly; Secure; SameSite=Lax; Path=/linked-role; Max-Age=0";
    if(url.searchParams.has("error")){return linkedRolePage(res,400,"Linking cancelled","Discord did not authorize the connection. You can retry from the Linked Roles screen.",{"set-cookie":clearCookie});}
    const code=url.searchParams.get("code"),state=url.searchParams.get("state"),stateCookie=cookie.elixe_lr_state;
    if(!code||!state||!stateCookie){return linkedRolePage(res,400,"Link expired","The authorization request was incomplete or expired. Start again from Discord.",{"set-cookie":clearCookie});}
    const [payload,signature]=state.split(".");
    let stateData=null;
    try{if(payload&&signature&&equal(signature,linkedRoleSign(payload))){stateData=JSON.parse(Buffer.from(payload,"base64url").toString("utf8"));}}catch{}
    if(!stateData||!equal(String(stateData.nonce||""),stateCookie)||!Number.isFinite(stateData.issuedAt)||Date.now()-stateData.issuedAt>600000||Date.now()<stateData.issuedAt){return linkedRolePage(res,403,"Verification expired","This link could not be verified. Start again from Discord.",{"set-cookie":clearCookie});}
    const appId=linkedRoleClientId();
    if(!appId||!linkedRoleClientSecret){return linkedRolePage(res,503,"Linking unavailable","The linked-role application is not configured yet.",{"set-cookie":clearCookie});}
    const tokenResponse=await fetch("https://discord.com/api/v10/oauth2/token",{method:"POST",headers:{"Content-Type":"application/x-www-form-urlencoded"},body:new URLSearchParams({client_id:appId,client_secret:linkedRoleClientSecret,grant_type:"authorization_code",code,redirect_uri:linkedRoleRedirectUri})});
    const tokenData=await tokenResponse.json().catch(()=>({}));
    if(!tokenResponse.ok||!tokenData.access_token){console.error("[LinkedRoles] OAuth token exchange failed:",tokenResponse.status,tokenData.error||"unknown error");return linkedRolePage(res,502,"Discord authorization failed","Discord could not complete the account connection. Please try again.",{"set-cookie":clearCookie});}
    const userResponse=await fetch("https://discord.com/api/v10/users/@me",{headers:{Authorization:"Bearer "+tokenData.access_token}});
    const user=await userResponse.json().catch(()=>({}));
    if(!userResponse.ok||!/^\d{17,20}$/.test(user.id||"")){return linkedRolePage(res,502,"Account check failed","Elixe could not verify the Discord account. Please try again.",{"set-cookie":clearCookie});}
    const ownerId=process.env.ELIXE_OWNER_USER_ID||"1367968697884606524",isOwner=user.id===ownerId;
    const connectionResponse=await fetch("https://discord.com/api/v10/users/@me/applications/"+appId+"/role-connection",{method:"PUT",headers:{Authorization:"Bearer "+tokenData.access_token,"Content-Type":"application/json"},body:JSON.stringify({platform_name:"Elixe",platform_username:String(user.username||"Discord user").slice(0,100),metadata:{elixe_owner:isOwner?1:0}})});
    if(!connectionResponse.ok){const detail=(await connectionResponse.text()).slice(0,500);console.error("[LinkedRoles] Role connection update failed:",connectionResponse.status,detail);return linkedRolePage(res,502,"Role connection failed","Discord accepted the sign-in but could not save the linked-role status. Please try again later.",{"set-cookie":clearCookie});}
    return linkedRolePage(res,200,isOwner?"Elixe owner verified":"Discord account connected",isOwner?"Your account qualifies for the Elixe Owner linked role. If the server role is configured with the Elixe Owner requirement, Discord can grant it.":"This Discord account is connected, but it does not qualify for the Elixe Owner linked role.",{"set-cookie":clearCookie});
   }
   if(req.method==="GET"&&url.pathname==="/roles-reorder"){
    const access=readRoleReorderToken(url.searchParams.get("token"));
    if(!access)return linkedRolePage(res,403,"Editor link expired","Run /roles-reorder in Discord to generate a fresh private editor link.");
    const page=await fs.readFile(path.join(process.cwd(),"dashboard","roles-reorder.html"));
    res.writeHead(200,{"content-type":"text/html; charset=utf-8","cache-control":"no-store","x-content-type-options":"nosniff","referrer-policy":"no-referrer"});
    return res.end(page);
   }
   if(url.pathname==="/api/roles-reorder"){
    const input=req.method==="POST"?await body(req):null;
    const token=req.method==="GET"?url.searchParams.get("token"):input?.token;
    const access=readRoleReorderToken(token);
    if(!access)return json(res,403,{error:"Editor link expired. Run /roles-reorder again in Discord."});
    const guild=client.guilds.cache.get(access.guildId);
    if(!guild)return json(res,503,{error:"Elixe is not connected to that server right now."});
    // A signed link is not a permanent permission grant: re-check the issuer on every use.
    const editor=await guild.members.fetch(access.userId).catch(()=>null);
    if(!editor)return json(res,403,{error:"The Discord account that created this editor link is no longer in the server."});
    if(editor.id!==guild.ownerId&&!editor.permissions.has(PermissionFlagsBits.ManageRoles))return json(res,403,{error:"Your Manage Roles permission is no longer available."});
    const bot=await guild.members.fetchMe();
    if(!bot.permissions.has(PermissionFlagsBits.ManageRoles))return json(res,403,{error:"Elixe needs Manage Roles permission."});
    await guild.roles.fetch();
    // The editor may only reorder roles below BOTH the bot and the requesting user.
    const movable=guild.roles.cache.filter(role=>role.id!==guild.id&&!role.managed&&role.editable&&role.position<bot.roles.highest.position&&role.position<editor.roles.highest.position).sort((a,b)=>b.position-a.position);
    if(req.method==="GET"){
     return json(res,200,{guildName:guild.name,botHighest:bot.roles.highest.name,roles:movable.map(role=>({id:role.id,name:role.name,color:role.hexColor,position:role.position}))});
    }
    if(req.method!=="POST")return json(res,405,{error:"Method not allowed."});
    const ids=Array.isArray(input?.roleIds)?input.roleIds.map(String):[];
    const currentIds=movable.map(role=>role.id);
    if(ids.length!==currentIds.length||new Set(ids).size!==ids.length||ids.some(id=>!currentIds.includes(id)))return json(res,400,{error:"The role list changed or contains invalid roles. Refresh the editor and try again."});
    const positions=movable.map(role=>role.position).sort((a,b)=>b-a);
    try{
     await guild.roles.setPositions(ids.map((role,idx)=>({role,position:positions[idx]})),"Role hierarchy reordered by Discord user "+access.userId+" through Elixe");
     await guild.roles.fetch();
     const updated=ids.map(id=>guild.roles.cache.get(id)).filter(Boolean).map(role=>({id:role.id,name:role.name,color:role.hexColor,position:role.position}));
     return json(res,200,{ok:true,roles:updated});
    }catch(error){console.error("[RolesReorder] Drag-and-drop save failed:",error);return json(res,400,{error:"Discord rejected the new order. Check Elixe's role hierarchy and Manage Roles permission."});}
   }
   if(req.method==="GET"&&url.pathname==="/healthz"){return json(res,200,{ok:true,live:true});}
   if(req.method==="POST"&&url.pathname==="/auth/login"){
    if(!dashboardEnabled)return json(res,503,{error:"Dashboard login is not configured."});
    const ip=req.socket.remoteAddress||"unknown",now=Date.now();let a=attempts.get(ip)||{count:0,until:now+600000};
    if(a.until<now)a={count:0,until:now+600000};if(a.count>=8)return json(res,429,{error:"Too many attempts. Wait 10 minutes."});
    if(req.headers.origin&&req.headers.host&&new URL(req.headers.origin).host!==req.headers.host)return json(res,403,{error:"Invalid request origin."});
    const input=await body(req);if(typeof input.password!=="string"||!equal(input.password,password)){a.count++;attempts.set(ip,a);return json(res,401,{error:"Incorrect dashboard password."});}
    attempts.delete(ip);const session=pack({admin:true,expiresAt:now+43200000});
    res.writeHead(200,{"set-cookie":"pp_admin="+session+"; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=43200","cache-control":"no-store"});return res.end(JSON.stringify({ok:true}));
   }
   if(req.method==="POST"&&url.pathname==="/auth/logout"){res.writeHead(200,{"set-cookie":"pp_admin=; HttpOnly; Secure; SameSite=Strict; Path=/; Max-Age=0"});return res.end("ok");}
   if(req.method==="GET"&&url.pathname.startsWith("/backup/download/")){
    const token=url.pathname.slice("/backup/download/".length);
    if(!/^[a-f0-9]{64}$/.test(token))return json(res,404,{error:"Download not found."});
    const backupDir=path.join(process.cwd(),"data","backups");
    let metadata;
    try{metadata=JSON.parse(await fs.readFile(path.join(backupDir,"download.json"),"utf8"));}catch{return json(res,404,{error:"No backup is available."});}
    const suppliedHash=crypto.createHash("sha256").update(token).digest("hex");
    if(typeof metadata.tokenHash!=="string"||!equal(suppliedHash,metadata.tokenHash)||metadata.expiresAt<=Date.now())return json(res,403,{error:"This download link is invalid or has expired. Generate a new backup from Discord."});
    const archivePath=path.join(backupDir,"Elixe • As-Full-Backup.zip");
    let stat;
    try{stat=await fs.stat(archivePath);}catch{return json(res,404,{error:"The backup archive is no longer available."});}
    res.writeHead(200,{"content-type":"application/zip","content-length":stat.size,"content-disposition":'attachment; filename="Elixe • As-Full-Backup.zip"',"cache-control":"private, no-store"});
    return createReadStream(archivePath).pipe(res);
   }
   if(url.pathname.startsWith("/api/")){
    if(!unpack(cookie.pp_admin))return json(res,401,{error:"Enter the dashboard password to continue."});
    if(req.headers.origin&&req.headers.host&&new URL(req.headers.origin).host!==req.headers.host)return json(res,403,{error:"Invalid request origin."});
    const guild=client.guilds.cache.get(guildId);if(!guild)return json(res,503,{error:"Bot is not connected to DASHBOARD_GUILD_ID. Check the server ID."});
    if(req.method==="GET"&&url.pathname==="/api/me")return json(res,200,{guild:{id:guild.id,name:guild.name,icon:guild.iconURL({size:128})}});
    const match=url.pathname.match(/^\/api\/guild\/(\d+)(?:\/(roles|settings))?$/);
    if(!match||match[1]!==guildId)return json(res,404,{error:"This dashboard is restricted to its configured server."});
    const config=getGuildConfig(guildId),bot=guild.members.me??await guild.members.fetchMe();
    if(req.method==="GET"){
     await guild.roles.fetch();
     const info=r=>({id:r.id,name:r.name,position:r.position,color:r.hexColor,managed:r.managed,editable:r.editable});
     const ranks=config.ranks.map(r=>guild.roles.cache.get(r.id)).filter(Boolean).map(info);
     const ignored=config.ignoredRoleIds.map(id=>guild.roles.cache.get(id)).filter(Boolean).map(info);
     const available=guild.roles.cache.filter(r=>r.id!==guildId&&!r.managed).sort((a,b)=>a.position-b.position).map(info);
     const channels=guild.channels.cache.filter(c=>c.isTextBased()&&c.guildId===guildId).map(c=>({id:c.id,name:c.name}));
     const members=await guild.members.fetch().catch(()=>guild.members.cache);
     const rankCounts=config.ranks.map(rank=>({id:rank.id,name:guild.roles.cache.get(rank.id)?.name||"Deleted role",count:members.filter(member=>member.roles.cache.has(rank.id)).size}));
     const leaderboard=members.map(member=>({id:member.id,name:member.displayName||member.user.username,avatar:member.user.displayAvatarURL({size:64}),rank:config.ranks.filter(rank=>member.roles.cache.has(rank.id)).sort((a,b)=>b.position-a.position)[0]})).filter(item=>item.rank).sort((a,b)=>b.rank.position-a.rank.position||a.name.localeCompare(b.name)).slice(0,10).map((item,index)=>({position:index+1,id:item.id,name:item.name,avatar:item.avatar,rankName:guild.roles.cache.get(item.rank.id)?.name||"Rank"}));
     const activity=config.history.slice(0,12).map(item=>({timestamp:item.timestamp,memberId:item.memberId,actorId:item.actorId,action:item.action,oldRankName:item.oldRankId?guild.roles.cache.get(item.oldRankId)?.name||"Deleted role":"Unranked",newRankName:item.newRankId?guild.roles.cache.get(item.newRankId)?.name||"Deleted role":"Unranked",reason:item.reason||""}));
     const rankedMembers=members.filter(member=>config.ranks.some(rank=>member.roles.cache.has(rank.id))).size;
     const pulseDays=Object.entries(config.pulse?.days||{}).sort((a,b)=>a[0].localeCompare(b[0])).slice(-7).map(([date,v])=>({date,messages:v.messages||0,joins:v.joins||0,leaves:v.leaves||0,active:(v.activeIds||[]).length}));
     const pulseTotals=pulseDays.reduce((a,v)=>({messages:a.messages+v.messages,joins:a.joins+v.joins,leaves:a.leaves+v.leaves}),{messages:0,joins:0,leaves:0});
     return json(res,200,{guild:{id:guild.id,name:guild.name,icon:guild.iconURL({size:128})},reliability:await getReliability?.()||{},stats:{members:members.size,rankedMembers,rankCount:config.ranks.length,botPing:client.ws.ping},pulse:{days:pulseDays,totals:pulseTotals},rankCounts,leaderboard,activity,ranks,ignored,available,channels,logChannelId:config.logChannelId||"",announceChannelId:config.announceChannelId||"",botReady:true});
    }
    if(req.method==="POST"){
     const input=await body(req);
     if(url.pathname.endsWith("/roles")){
      const isBulk=input.action==="addMany"||input.action==="ignoreMany";const role=isBulk?null:guild.roles.cache.get(String(input.roleId||""));if(!isBulk&&(!role||role.id===guildId||role.managed))return json(res,400,{error:"Choose a normal server role."});
      if(input.action==="addMany"||input.action==="ignoreMany"){
       const ids=[...new Set(Array.isArray(input.roleIds)?input.roleIds.map(String):[])];
       if(!ids.length||ids.length>100)return json(res,400,{error:"Select between 1 and 100 roles."});
       const selected=ids.map(id=>guild.roles.cache.get(id));
       if(selected.some(r=>!r||r.id===guildId||r.managed))return json(res,400,{error:"One or more selected roles are invalid."});
       if(input.action==="addMany"){
        if(selected.some(r=>r.position>=bot.roles.highest.position||!r.editable))return json(res,400,{error:"Move the bot's role above every selected rank first."});
        let position=Math.max(1,Math.min(100,Number(input.position)||config.ranks.length+1));
        for(const selectedRole of selected){
         config.ranks=config.ranks.filter(r=>r.id!==selectedRole.id);
         config.ranks.splice(Math.min(position-1,config.ranks.length),0,{id:selectedRole.id,position});
         config.ignoredRoleIds=config.ignoredRoleIds.filter(id=>id!==selectedRole.id);
         position++;
        }
        config.ranks.forEach((rank,index)=>rank.position=index+1);
       }else{
        for(const selectedRole of selected){
         config.ranks=config.ranks.filter(r=>r.id!==selectedRole.id);
         if(!config.ignoredRoleIds.includes(selectedRole.id))config.ignoredRoleIds.push(selectedRole.id);
        }
        config.ranks.forEach((rank,index)=>rank.position=index+1);
       }
      }
      else if(input.action==="add"){if(role.position>=bot.roles.highest.position||!role.editable)return json(res,400,{error:"Move the bot's role above this role first."});const position=Math.max(1,Math.min(100,Number(input.position)||config.ranks.length+1));config.ranks=config.ranks.filter(r=>r.id!==role.id);config.ranks.push({id:role.id,position});config.ranks.sort((a,b)=>a.position-b.position);config.ranks.forEach((rank,index)=>rank.position=index+1);config.ignoredRoleIds=config.ignoredRoleIds.filter(id=>id!==role.id);}
      else if(input.action==="remove"){config.ranks=config.ranks.filter(r=>r.id!==role.id);config.ranks.forEach((rank,index)=>rank.position=index+1);}
      else if(input.action==="move"){const from=config.ranks.findIndex(r=>r.id===role.id);const to=Math.max(0,Math.min(config.ranks.length-1,Number(input.position)-1));if(from<0)return json(res,404,{error:"Rank not found."});const [moved]=config.ranks.splice(from,1);config.ranks.splice(to,0,moved);config.ranks.forEach((rank,index)=>rank.position=index+1);}
      else if(input.action==="ignore"){config.ranks=config.ranks.filter(r=>r.id!==role.id);if(!config.ignoredRoleIds.includes(role.id))config.ignoredRoleIds.push(role.id);}
      else if(input.action==="unignore")config.ignoredRoleIds=config.ignoredRoleIds.filter(id=>id!==role.id);
      else return json(res,400,{error:"Unknown role action."});
     } else if(url.pathname.endsWith("/settings")){
      for(const key of ["logChannelId","announceChannelId"]){const id=input[key]||null;if(id&&!guild.channels.cache.get(id)?.isTextBased())return json(res,400,{error:"Choose a valid text channel."});config[key]=id;}
     } else return json(res,404,{error:"Not found."});
     await saveDatabase();return json(res,200,{ok:true});
    }
    return json(res,405,{error:"Method not allowed."});
   }
   if(req.method==="GET"&&(url.pathname==="/"||url.pathname==="/index.html"||url.pathname==="/public")){const page=await fs.readFile(publicHtmlPath);res.writeHead(200,{"content-type":"text/html; charset=utf-8","cache-control":"no-store","x-content-type-options":"nosniff"});return res.end(page);}
   if(req.method==="GET"&&url.pathname==="/dashboard"){const page=await fs.readFile(htmlPath);res.writeHead(200,{"content-type":"text/html; charset=utf-8","cache-control":"no-store","x-content-type-options":"nosniff"});return res.end(page);}
   res.writeHead(404,{"content-type":"text/plain"});res.end("Not found");
  } catch(error){console.error("Dashboard error:",error);if(!res.headersSent)json(res,500,{error:"Dashboard request failed. Check hosting logs."});else res.end();}
 });
 const port=Number(process.env.PORT)||3000;server.listen(port,"0.0.0.0",()=>console.log("Elixe • As single-server dashboard listening on port "+port));
 return {
  createRoleReorderUrl,
  close: async () => {
   await new Promise(resolve => {
    if (!server.listening) return resolve();
    server.close(() => resolve());
   });
   await customerPortal.close();
  }
 };
}
