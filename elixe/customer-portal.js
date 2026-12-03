import crypto from "node:crypto";
import pg from "pg";
import {getConfig,saveConfig,listSecurityEvents,createSubscriptionCodes,listSubscriptionCodes,revokeSubscriptionCode,getGuildEntitlement} from "./storage.js";
import {validateCustomerConfig} from "./config-validation.js";
const {Pool}=pg;
const snowflake=v=>/^\d{17,20}$/.test(String(v||""));
const json=(res,status,data)=>{res.writeHead(status,{"content-type":"application/json; charset=utf-8","cache-control":"no-store"});res.end(JSON.stringify(data));};
const html=(res,status,title,message)=>{res.writeHead(status,{"content-type":"text/html; charset=utf-8","cache-control":"no-store","x-content-type-options":"nosniff"});res.end("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>"+title+"</title><body style='margin:0;background:#0b0a12;color:#f5f2ff;font:16px system-ui;display:grid;min-height:100vh;place-items:center'><main style='max-width:520px;padding:32px;text-align:center'><h1>"+title+"</h1><p>"+message+"</p><a href='/public' style='color:#c4b5fd'>Return to Elixe</a></main></body>");};
const parseCookies=h=>Object.fromEntries((h||"").split(";").map(x=>x.trim().split(/=(.*)/s).slice(0,2)).filter(x=>x.length===2));
const b64=v=>Buffer.from(v).toString("base64url");
export function createCustomerPortal({client}={}){
 let databaseUrl=process.env.DATABASE_URL;
  if(databaseUrl){
   try{
    const parsed=new URL(databaseUrl);
    const sslMode=parsed.searchParams.get("sslmode");
    if(!sslMode||["prefer","require","verify-ca"].includes(sslMode))parsed.searchParams.set("sslmode","verify-full");
    databaseUrl=parsed.toString();
   }catch{}
  }
 const clientId=process.env.DISCORD_CLIENT_ID||process.env.CLIENT_ID;
 const clientSecret=process.env.DISCORD_CLIENT_SECRET;
 const base=(process.env.DASHBOARD_URL||"").replace(/\/+$/,"");
 const redirect=process.env.DISCORD_CUSTOMER_REDIRECT_URI||(base?base+"/auth/discord/callback":null);
 const stateSecret=process.env.DASHBOARD_SESSION_SECRET;
 const encryptionRaw=process.env.DASHBOARD_OAUTH_ENCRYPTION_KEY||"";
 const encryptionKey=/^[a-f0-9]{64}$/i.test(encryptionRaw)?Buffer.from(encryptionRaw,"hex"):null;
 const adminOwnerId=process.env.ELIXE_OWNER_ID||process.env.BOT_OWNER_ID||"1367968697884606524";
 const pool=databaseUrl?new Pool({connectionString:databaseUrl,max:3,connectionTimeoutMillis:8000}):null;
 if(pool)pool.on("error",error=>console.error("[Elixe Portal] Unexpected idle PostgreSQL client error:",error.message));
 let ready=false;
 const hmac=v=>crypto.createHmac("sha256",stateSecret||"disabled").update(v).digest("base64url");
 const encrypt=value=>{if(!encryptionKey)throw Error("OAuth token encryption key is not configured");const iv=crypto.randomBytes(12),cipher=crypto.createCipheriv("aes-256-gcm",encryptionKey,iv),data=Buffer.concat([cipher.update(value,"utf8"),cipher.final()]);return [b64(iv),b64(cipher.getAuthTag()),b64(data)].join(".");};
 const decrypt=value=>{const [iv,tag,data]=String(value).split(".");const decipher=crypto.createDecipheriv("aes-256-gcm",encryptionKey,Buffer.from(iv,"base64url"));decipher.setAuthTag(Buffer.from(tag,"base64url"));return Buffer.concat([decipher.update(Buffer.from(data,"base64url")),decipher.final()]).toString("utf8");};
 async function init(){
  if(!pool)return;
  await pool.query("CREATE TABLE IF NOT EXISTS elixe_customer_sessions(session_hash TEXT PRIMARY KEY,user_id TEXT NOT NULL,username TEXT NOT NULL,avatar TEXT,access_token_enc TEXT NOT NULL,refresh_token_enc TEXT NOT NULL,expires_at TIMESTAMPTZ NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),last_seen_at TIMESTAMPTZ NOT NULL DEFAULT NOW())");
  await pool.query("ALTER TABLE elixe_customer_sessions ADD COLUMN IF NOT EXISTS session_expires_at TIMESTAMPTZ NOT NULL DEFAULT (NOW()+INTERVAL '30 days')");
  await pool.query("CREATE INDEX IF NOT EXISTS elixe_customer_sessions_user_idx ON elixe_customer_sessions(user_id)");
  await pool.query("CREATE TABLE IF NOT EXISTS elixe_billing_prices(plan_key TEXT NOT NULL,currency CHAR(3) NOT NULL CHECK(currency IN ('PKR','USD')),amount_minor BIGINT NOT NULL CHECK(amount_minor>=0),active BOOLEAN NOT NULL DEFAULT TRUE,updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),PRIMARY KEY(plan_key,currency))");
  await pool.query("CREATE TABLE IF NOT EXISTS elixe_subscriptions(id BIGSERIAL PRIMARY KEY,user_id TEXT NOT NULL,guild_id TEXT NOT NULL,plan_key TEXT NOT NULL,currency CHAR(3) NOT NULL CHECK(currency IN ('PKR','USD')),status TEXT NOT NULL CHECK(status IN ('pending','active','past_due','cancelled','expired')),provider TEXT,provider_customer_id TEXT,provider_subscription_id TEXT,period_start TIMESTAMPTZ,period_end TIMESTAMPTZ,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),UNIQUE(provider,provider_subscription_id))");
  await pool.query("CREATE INDEX IF NOT EXISTS elixe_subscriptions_guild_idx ON elixe_subscriptions(guild_id,status)");
  await pool.query("ALTER TABLE elixe_subscriptions ADD COLUMN IF NOT EXISTS grant_source TEXT NOT NULL DEFAULT 'payment'");
  await pool.query("ALTER TABLE elixe_subscriptions ADD COLUMN IF NOT EXISTS granted_by TEXT");
  await pool.query("ALTER TABLE elixe_subscriptions ADD COLUMN IF NOT EXISTS grant_note TEXT");
  await pool.query("CREATE INDEX IF NOT EXISTS elixe_subscriptions_user_guild_idx ON elixe_subscriptions(user_id,guild_id,status)");
  await pool.query("CREATE TABLE IF NOT EXISTS elixe_subscription_audit(id BIGSERIAL PRIMARY KEY,user_id TEXT NOT NULL,guild_id TEXT NOT NULL,plan_key TEXT NOT NULL,action TEXT NOT NULL,actor_id TEXT NOT NULL,note TEXT,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())");
  await pool.query("CREATE TABLE IF NOT EXISTS elixe_payment_events(provider TEXT NOT NULL,event_id TEXT NOT NULL,received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),processed_at TIMESTAMPTZ,PRIMARY KEY(provider,event_id))");
  ready=true;
 }
 async function getSession(req){
  if(!ready)return null;
  const raw=parseCookies(req.headers.cookie).elixe_customer;
  if(!raw||!/^[a-f0-9]{64}$/.test(raw))return null;
  const hash=crypto.createHash("sha256").update(raw).digest("hex");
  const {rows}=await pool.query("SELECT * FROM elixe_customer_sessions WHERE session_hash=$1 AND session_expires_at>NOW()",[hash]);
  if(!rows[0])return null;
  await pool.query("UPDATE elixe_customer_sessions SET last_seen_at=NOW() WHERE session_hash=$1",[hash]);
  return {...rows[0],raw,hash};
 }
 async function discordRequest(path,token,options={}){return fetch("https://discord.com/api/v10"+path,{...options,headers:{...(options.headers||{}),Authorization:"Bearer "+token}});}
 async function freshAccess(session){
  if(new Date(session.expires_at).getTime()>Date.now()+60000)return decrypt(session.access_token_enc);
  const refresh=decrypt(session.refresh_token_enc);
  const response=await fetch("https://discord.com/api/v10/oauth2/token",{method:"POST",headers:{"content-type":"application/x-www-form-urlencoded"},body:new URLSearchParams({client_id:clientId,client_secret:clientSecret,grant_type:"refresh_token",refresh_token:refresh})});
  const data=await response.json().catch(()=>({}));
  if(!response.ok||!data.access_token)throw Error("Discord session expired; please sign in again");
  await pool.query("UPDATE elixe_customer_sessions SET access_token_enc=$1,refresh_token_enc=$2,expires_at=NOW()+($3||' seconds')::interval WHERE session_hash=$4",[encrypt(data.access_token),encrypt(data.refresh_token||refresh),String(data.expires_in||604800),session.hash]);
  return data.access_token;
 }
 async function handle(req,res,url){
  if(req.method==="POST"){
   const origin=req.headers.origin,host=req.headers.host;
   if(!origin||!host){json(res,403,{error:"A same-origin request is required."});return true;}
   try{const parsed=new URL(origin),forwarded=String(req.headers["x-forwarded-proto"]||"https").split(",")[0].trim();if(parsed.host!==host||parsed.protocol!==forwarded+":"){json(res,403,{error:"Invalid request origin."});return true;}}catch{json(res,403,{error:"Invalid request origin."});return true;}
  }
  if(!url.pathname.startsWith("/auth/discord")&&!url.pathname.startsWith("/api/customer/")&&!url.pathname.startsWith("/api/billing/")&&!url.pathname.startsWith("/api/admin/"))return false;
  if(!ready){json(res,503,{error:"Customer portal storage is not ready. Configure DATABASE_URL and restart the service."});return true;}
  if(url.pathname==="/auth/discord"&&req.method==="GET"){
   if(!clientId||!clientSecret||!redirect||!stateSecret||stateSecret.length<32||!encryptionKey){json(res,503,{error:"Discord customer sign-in is not configured. Required: DISCORD_CLIENT_ID, DISCORD_CLIENT_SECRET, DASHBOARD_URL (or DISCORD_CUSTOMER_REDIRECT_URI), DASHBOARD_SESSION_SECRET and DASHBOARD_OAUTH_ENCRYPTION_KEY (64 hex characters)."});return true;}
   const nonce=crypto.randomBytes(24).toString("hex"),payload=b64(JSON.stringify({nonce,at:Date.now()})),state=payload+"."+hmac(payload);
   res.writeHead(302,{"location":"https://discord.com/oauth2/authorize?"+new URLSearchParams({client_id:clientId,redirect_uri:redirect,response_type:"code",scope:"identify guilds",state,prompt:"consent"}),"set-cookie":"elixe_oauth_state="+nonce+"; HttpOnly; Secure; SameSite=Lax; Path=/auth/discord; Max-Age=600","cache-control":"no-store"});res.end();return true;
  }
  if(url.pathname==="/auth/discord/callback"&&req.method==="GET"){
   const clear="elixe_oauth_state=; HttpOnly; Secure; SameSite=Lax; Path=/auth/discord; Max-Age=0";
   const cookies=parseCookies(req.headers.cookie),state=url.searchParams.get("state"),code=url.searchParams.get("code");
   if(url.searchParams.has("error")){html(res,400,"Discord sign-in cancelled","You did not authorize Elixe.");return true;}
   if(!state||!code||!cookies.elixe_oauth_state){html(res,400,"Sign-in expired","Please start Discord sign-in again.");return true;}
   const [payload,sig]=state.split(".");let data;
   try{const expected=Buffer.from(hmac(payload||""));if(!payload||!sig||Buffer.byteLength(sig)!==expected.length||!crypto.timingSafeEqual(Buffer.from(sig),expected))throw Error();data=JSON.parse(Buffer.from(payload,"base64url").toString());}catch{res.writeHead(403,{"set-cookie":clear});res.end("Invalid OAuth state");return true;}
   if(data.nonce!==cookies.elixe_oauth_state||Date.now()-data.at>600000||Date.now()<data.at){res.writeHead(403,{"set-cookie":clear});res.end("Expired OAuth state");return true;}
   const tokenRes=await fetch("https://discord.com/api/v10/oauth2/token",{method:"POST",headers:{"content-type":"application/x-www-form-urlencoded"},body:new URLSearchParams({client_id:clientId,client_secret:clientSecret,grant_type:"authorization_code",code,redirect_uri:redirect})});
   const tokens=await tokenRes.json().catch(()=>({}));
   if(!tokenRes.ok||!tokens.access_token){console.error("[Elixe OAuth] Discord token exchange rejected",JSON.stringify({status:tokenRes.status,error:typeof tokens.error==="string"?tokens.error:"unknown",error_description:typeof tokens.error_description==="string"?tokens.error_description.slice(0,240):undefined,clientIdConfigured:Boolean(clientId),clientIdMatchesExpected:clientId==="1570504452400746689",redirectConfigured:Boolean(redirect),redirectPath:redirect?new URL(redirect).pathname:null}));res.writeHead(502,{"set-cookie":clear});res.end("Discord token exchange failed. Check Railway logs for the safe OAuth error code.");return true;}
   const userRes=await discordRequest("/users/@me",tokens.access_token),user=await userRes.json().catch(()=>({}));
   if(!userRes.ok||!snowflake(user.id)){res.writeHead(502,{"set-cookie":clear});res.end("Could not verify your Discord account.");return true;}
   const raw=crypto.randomBytes(32).toString("hex"),hash=crypto.createHash("sha256").update(raw).digest("hex");
   await pool.query("INSERT INTO elixe_customer_sessions(session_hash,user_id,username,avatar,access_token_enc,refresh_token_enc,expires_at,session_expires_at) VALUES($1,$2,$3,$4,$5,$6,NOW()+($7||' seconds')::interval,NOW()+INTERVAL '30 days')",[hash,user.id,String(user.global_name||user.username||"Discord user").slice(0,100),user.avatar||null,encrypt(tokens.access_token),encrypt(tokens.refresh_token||""),String(tokens.expires_in||604800)]);
   res.writeHead(302,{"location":"/app","set-cookie":["elixe_customer="+raw+"; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=2592000",clear],"cache-control":"no-store"});res.end();return true;
  }
  if(url.pathname==="/auth/discord/logout"&&req.method==="POST"){
   const s=await getSession(req);if(s)await pool.query("DELETE FROM elixe_customer_sessions WHERE session_hash=$1",[s.hash]);
   res.writeHead(204,{"set-cookie":"elixe_customer=; HttpOnly; Secure; SameSite=Lax; Path=/; Max-Age=0"});res.end();return true;
  }
  if(url.pathname==="/api/billing/plans"&&req.method==="GET"){
   const {rows}=await pool.query("SELECT plan_key,currency,amount_minor FROM elixe_billing_prices WHERE active=TRUE ORDER BY plan_key,currency");
   json(res,200,{currencies:["PKR","USD"],plans:rows.map(r=>({plan:r.plan_key,currency:r.currency,amountMinor:Number(r.amount_minor)})),checkoutEnabled:false});return true;
  }
  if(url.pathname==="/api/admin/codes"&&(req.method==="GET"||req.method==="POST")){
   const session=await getSession(req);
   if(!session){json(res,401,{error:"Sign in with the owner Discord account."});return true;}
   if(session.user_id!==adminOwnerId){json(res,403,{error:"Owner access required."});return true;}
   if(req.method==="GET"){
    const codes=await listSubscriptionCodes(100);
    json(res,200,{codes});return true;
   }
   let raw="";for await(const chunk of req){raw+=chunk;if(raw.length>6000){json(res,413,{error:"Request too large"});return true;}}
   let input;try{input=JSON.parse(raw||"{}");}catch{json(res,400,{error:"Invalid JSON"});return true;}
   try{
    if(input.action==="generate"){
     const codes=await createSubscriptionCodes({plan:input.plan,count:Number(input.count),durationDays:Number(input.durationDays),createdBy:session.user_id,expiresAt:input.expiresAt||null});
     json(res,201,{ok:true,codes});return true;
    }
    if(input.action==="revoke"){
     const id=Number(input.id);
     if(!Number.isSafeInteger(id)||id<1){json(res,400,{error:"Invalid code record."});return true;}
     const revoked=await revokeSubscriptionCode(id);
     if(!revoked){json(res,404,{error:"Code not found or already redeemed/revoked."});return true;}
     json(res,200,{ok:true});return true;
    }
    json(res,400,{error:"Action must be generate or revoke."});return true;
   }catch(error){json(res,400,{error:error.message||"Could not manage subscription codes."});return true;}
  }
  if(url.pathname==="/api/admin/subscriptions"&&(req.method==="GET"||req.method==="POST")){
   const session=await getSession(req);
   if(!session){json(res,401,{error:"Sign in with the owner Discord account."});return true;}
   if(session.user_id!==adminOwnerId){json(res,403,{error:"Owner access required."});return true;}
   if(req.method==="GET"){
    const {rows}=await pool.query("SELECT id,user_id,guild_id,plan_key,status,grant_source,granted_by,grant_note,period_start,period_end,created_at FROM elixe_subscriptions WHERE grant_source='manual' ORDER BY created_at DESC LIMIT 100");
    json(res,200,{subscriptions:rows});return true;
   }
   let raw="";for await(const chunk of req){raw+=chunk;if(raw.length>5000){json(res,413,{error:"Request too large"});return true;}}
   let input;try{input=JSON.parse(raw||"{}");}catch{json(res,400,{error:"Invalid JSON"});return true;}
   const userId=String(input.userId||"").trim(),guildId=String(input.guildId||"").trim(),action=input.action;
   if(!snowflake(userId)||!snowflake(guildId)){json(res,400,{error:"Enter valid Discord user and server IDs."});return true;}
   const note=String(input.note||"").trim().slice(0,300)||null;
   const db=await pool.connect();
   try{
    await db.query("BEGIN");
    if(action==="grant"){
     const plan=String(input.plan||"").toLowerCase();
     if(!["pro","elite","enterprise"].includes(plan)){await db.query("ROLLBACK");json(res,400,{error:"Choose Pro, Elite or Enterprise."});return true;}
     const days=Number(input.days??30);
     if(!Number.isInteger(days)||days<0||days>3650){await db.query("ROLLBACK");json(res,400,{error:"Duration must be 0 (lifetime) to 3650 days."});return true;}
     await db.query("UPDATE elixe_subscriptions SET status='cancelled',updated_at=NOW() WHERE user_id=$1 AND guild_id=$2 AND status='active'",[userId,guildId]);
     const inserted=await db.query("INSERT INTO elixe_subscriptions(user_id,guild_id,plan_key,currency,status,provider,provider_customer_id,provider_subscription_id,period_start,period_end,grant_source,granted_by,grant_note) VALUES($1,$2,$3,'USD','active','manual',$4,$5,NOW(),CASE WHEN $6=0 THEN NULL ELSE NOW()+($6::text||' days')::interval END,'manual',$4,$7) RETURNING id,user_id,guild_id,plan_key,status,period_start,period_end,grant_source,granted_by,grant_note,created_at",[userId,guildId,plan,session.user_id,crypto.randomUUID(),days,note]);
     await db.query("INSERT INTO elixe_subscription_audit(user_id,guild_id,plan_key,action,actor_id,note) VALUES($1,$2,$3,'grant',$4,$5)",[userId,guildId,plan,session.user_id,note]);
     await db.query("COMMIT");json(res,200,{ok:true,subscription:inserted.rows[0]});return true;
    }
    if(action==="revoke"){
     const updated=await db.query("UPDATE elixe_subscriptions SET status='cancelled',updated_at=NOW() WHERE user_id=$1 AND guild_id=$2 AND status='active' RETURNING id,plan_key",[userId,guildId]);
     if(!updated.rowCount){await db.query("ROLLBACK");json(res,404,{error:"No active subscription found for that user and server."});return true;}
     const plan=updated.rows[0].plan_key;
     await db.query("INSERT INTO elixe_subscription_audit(user_id,guild_id,plan_key,action,actor_id,note) VALUES($1,$2,$3,'revoke',$4,$5)",[userId,guildId,plan,session.user_id,note]);
     await db.query("COMMIT");json(res,200,{ok:true,revoked:updated.rowCount});return true;
    }
    await db.query("ROLLBACK");json(res,400,{error:"Action must be grant or revoke."});return true;
   }catch(error){await db.query("ROLLBACK").catch(()=>{});console.error("[Elixe admin subscriptions]",error.message);json(res,500,{error:"Could not update the subscription."});return true;}
   finally{db.release();}
  }
  if(url.pathname.startsWith("/api/customer/")){
   const s=await getSession(req);if(!s){json(res,401,{error:"Sign in with Discord to continue."});return true;}
   if(url.pathname==="/api/customer/me"&&req.method==="GET"){json(res,200,{user:{id:s.user_id,username:s.username,avatar:s.avatar}});return true;}
   if(url.pathname==="/api/customer/servers"&&req.method==="GET"){
    try{
     const access=await freshAccess(s),response=await discordRequest("/users/@me/guilds?with_counts=true",access),guilds=await response.json().catch(()=>[]);
     if(!response.ok||!Array.isArray(guilds)){json(res,502,{error:"Discord could not return your server list."});return true;}
     const botGuildIds=new Set(client.guilds.cache.keys());
     const manageable=guilds.filter(g=>snowflake(g.id)&&((BigInt(g.permissions||"0")&BigInt(0x20))===BigInt(0x20)||g.owner===true)).map(g=>({id:g.id,name:g.name,icon:g.icon?("https://cdn.discordapp.com/icons/"+g.id+"/"+g.icon+".png?size=128"):null,owner:g.owner===true,botAdded:botGuildIds.has(g.id)}));
     json(res,200,{servers:manageable});return true;
    }catch(error){json(res,401,{error:"Your Discord session needs refreshing. Sign in again."});return true;}
   }
   if(url.pathname==="/api/customer/events"&&req.method==="GET"){
    const guildId=url.searchParams.get("guildId");
    if(!snowflake(guildId)){json(res,400,{error:"Invalid server ID"});return true;}
    try{
     const access=await freshAccess(s),response=await discordRequest("/users/@me/guilds",access),guilds=await response.json().catch(()=>[]);
     const allowed=Array.isArray(guilds)&&guilds.some(g=>g.id===guildId&&(g.owner===true||((BigInt(g.permissions||"0")&BigInt(0x20))===BigInt(0x20))));
     if(!allowed){json(res,403,{error:"You must own this server or have Manage Server permission."});return true;}
     if(!client?.guilds?.cache?.has(guildId)){json(res,409,{error:"Add Elixe to this server before viewing its security activity."});return true;}
     const entitlement=await getGuildEntitlement(guildId);
     if(!entitlement.active){json(res,402,{error:"This server has no active Elixe subscription. Redeem a code with ?redeem CODE to unlock protection.",entitlement});return true;}
     const events=await listSecurityEvents(guildId,30);
     json(res,200,{events});return true;
    }catch(error){console.error("[Elixe events API]",error.message);json(res,502,{error:"Could not load this server's security activity."});return true;}
   }
   if(url.pathname==="/api/customer/config"&&(req.method==="GET"||req.method==="POST")){
    let input={};
    if(req.method==="GET")input.guildId=url.searchParams.get("guildId");
    else{let raw="";for await(const chunk of req){raw+=chunk;if(raw.length>12000){json(res,413,{error:"Request too large"});return true;}}try{input=JSON.parse(raw||"{}");}catch{json(res,400,{error:"Invalid JSON"});return true;}}
    if(!snowflake(input.guildId)){json(res,400,{error:"Invalid server ID"});return true;}
    try{
     const access=await freshAccess(s),response=await discordRequest("/users/@me/guilds",access),guilds=await response.json().catch(()=>[]);
     const allowed=Array.isArray(guilds)&&guilds.some(g=>g.id===input.guildId&&(g.owner===true||((BigInt(g.permissions||"0")&BigInt(0x20))===BigInt(0x20))));
     if(!allowed){json(res,403,{error:"You must own this server or have Manage Server permission."});return true;}
     const guild=client?.guilds?.cache?.get(input.guildId);
     if(!guild){json(res,409,{error:"Add Elixe to this server before configuring protection."});return true;}
     const entitlement=await getGuildEntitlement(input.guildId);
     if(req.method==="GET"){
      const config=await getConfig(input.guildId);
      const me=guild.members.me||await guild.members.fetchMe().catch(()=>null);
      const channels=[...guild.channels.cache.values()].filter(ch=>ch.isTextBased()&&!ch.isThread()&&ch.guildId===guild.id&&me&&ch.permissionsFor(me)?.has("SendMessages")&&ch.permissionsFor(me)?.has("EmbedLinks")).map(ch=>({id:ch.id,name:ch.name})).sort((a,b)=>a.name.localeCompare(b.name));
      json(res,200,{guild:{id:guild.id,name:guild.name},config,channels,entitlement});return true;
     }
     if(!entitlement.active){json(res,402,{error:"An active Elixe subscription is required to change protection settings. Redeem a code with ?redeem CODE.",entitlement});return true;}
     const next=await validateCustomerConfig(input.config,await getConfig(input.guildId),guild);
     await saveConfig(input.guildId,next);
     json(res,200,{ok:true,config:next});return true;
    }catch(error){json(res,400,{error:error.message||"Could not load or save server configuration."});return true;}
   }
   if(url.pathname==="/api/customer/select-server"&&req.method==="POST"){
    let raw="";for await(const chunk of req){raw+=chunk;if(raw.length>4000){json(res,413,{error:"Request too large"});return true;}}
    let input;try{input=JSON.parse(raw||"{}");}catch{json(res,400,{error:"Invalid JSON"});return true;}
    if(!snowflake(input.guildId)){json(res,400,{error:"Invalid server ID"});return true;}
    try{
     const access=await freshAccess(s),response=await discordRequest("/users/@me/guilds",access),guilds=await response.json().catch(()=>[]);
     const allowed=Array.isArray(guilds)&&guilds.some(g=>g.id===input.guildId&&(g.owner===true||((BigInt(g.permissions||"0")&BigInt(0x20))===BigInt(0x20))));
     if(!allowed){json(res,403,{error:"You must own the server or have Manage Server permission."});return true;}
     const botIn=client.guilds.cache.has(input.guildId);
     const inviteUrl=process.env.ELIXE_INVITE_URL||(clientId?"https://discord.com/oauth2/authorize?"+new URLSearchParams({client_id:clientId,permissions:"1879133334",scope:"bot applications.commands",guild_id:input.guildId,disable_guild_select:"true"}).toString():null);
     json(res,200,{ok:true,guildId:input.guildId,botAdded:botIn,inviteRequired:!botIn,inviteUrl});return true;
    }catch{json(res,502,{error:"Could not verify server permissions with Discord."});return true;}
   }
   json(res,404,{error:"Customer endpoint not found."});return true;
  }
  return false;
 }
 async function close(){ready=false;if(pool)await pool.end();}
 return {init,handle,close};
}
