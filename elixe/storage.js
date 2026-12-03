import pg from "pg";
import crypto from "node:crypto";
const { Pool } = pg;
let pool;
const configCache = new Map();
const CACHE_TTL_MS = 3000;
const cacheConfig = (id, value) => configCache.set(id, { value: structuredClone(value), expiresAt: Date.now() + CACHE_TTL_MS });
export const defaults = () => ({version:1,logChannelId:null,trustedUserIds:[],modules:{antiNuke:true,joinProtection:true,auditMonitoring:true},thresholds:{actions:3,seconds:12,joins:8,joinSeconds:15},lockdownActive:false,lockdownSnapshots:[]});
function normalizePgConnectionString(value) {
 try {
  const url = new URL(value);
  const mode = url.searchParams.get("sslmode");
  if (!mode || ["prefer", "require", "verify-ca"].includes(mode)) url.searchParams.set("sslmode", "verify-full");
  return url.toString();
 } catch { return value; }
}

export async function initStore(){
 if(!process.env.DATABASE_URL) throw new Error("DATABASE_URL is required; refusing to start without durable config.");
 pool=new Pool({connectionString:normalizePgConnectionString(process.env.DATABASE_URL),max:5,connectionTimeoutMillis:8000});
 pool.on("error",error=>console.error("[Elixe Storage] Unexpected idle PostgreSQL client error:",error.message));
 await pool.query("SELECT 1");
 await pool.query("CREATE TABLE IF NOT EXISTS elixe_guild_config(guild_id TEXT PRIMARY KEY,config JSONB NOT NULL,updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())");
 await pool.query("CREATE TABLE IF NOT EXISTS elixe_security_events(id BIGSERIAL PRIMARY KEY,guild_id TEXT NOT NULL,kind TEXT NOT NULL,severity TEXT NOT NULL,title TEXT NOT NULL,summary TEXT NOT NULL,actor_id TEXT,target_id TEXT,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())");
 await pool.query("CREATE INDEX IF NOT EXISTS elixe_security_events_guild_created_idx ON elixe_security_events(guild_id,created_at DESC)");
 await pool.query("CREATE TABLE IF NOT EXISTS elixe_subscriptions(id BIGSERIAL PRIMARY KEY,user_id TEXT NOT NULL,guild_id TEXT NOT NULL,plan_key TEXT NOT NULL,currency CHAR(3) NOT NULL DEFAULT 'USD' CHECK(currency IN ('PKR','USD')),status TEXT NOT NULL CHECK(status IN ('pending','active','past_due','cancelled','expired')),provider TEXT,provider_customer_id TEXT,provider_subscription_id TEXT,period_start TIMESTAMPTZ,period_end TIMESTAMPTZ,grant_source TEXT NOT NULL DEFAULT 'payment',granted_by TEXT,grant_note TEXT,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),UNIQUE(provider,provider_subscription_id))");
 await pool.query("ALTER TABLE elixe_subscriptions ADD COLUMN IF NOT EXISTS grant_source TEXT NOT NULL DEFAULT 'payment'");
 await pool.query("ALTER TABLE elixe_subscriptions ADD COLUMN IF NOT EXISTS granted_by TEXT");
 await pool.query("ALTER TABLE elixe_subscriptions ADD COLUMN IF NOT EXISTS grant_note TEXT");
 await pool.query("CREATE TABLE IF NOT EXISTS elixe_subscription_audit(id BIGSERIAL PRIMARY KEY,user_id TEXT NOT NULL,guild_id TEXT NOT NULL,plan_key TEXT NOT NULL,action TEXT NOT NULL,actor_id TEXT NOT NULL,note TEXT,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())");
 await pool.query("CREATE TABLE IF NOT EXISTS elixe_subscription_codes(code_hash TEXT PRIMARY KEY,code_hint TEXT NOT NULL,plan_key TEXT NOT NULL,duration_days INTEGER NOT NULL CHECK(duration_days>=0),status TEXT NOT NULL DEFAULT 'available' CHECK(status IN ('available','redeemed','revoked','expired')),created_by TEXT NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),expires_at TIMESTAMPTZ,redeemed_by TEXT,redeemed_guild_id TEXT,redeemed_at TIMESTAMPTZ,subscription_id BIGINT)");
 await pool.query("ALTER TABLE elixe_subscription_codes ADD COLUMN IF NOT EXISTS id BIGSERIAL");
 await pool.query("CREATE UNIQUE INDEX IF NOT EXISTS elixe_subscription_codes_id_idx ON elixe_subscription_codes(id)");
 await pool.query("CREATE INDEX IF NOT EXISTS elixe_subscription_codes_status_idx ON elixe_subscription_codes(status,created_at DESC)");
}
export async function getConfig(id){
 const cached=configCache.get(id);
 if(cached&&cached.expiresAt>Date.now())return structuredClone(cached.value);
 if(cached)configCache.delete(id);
 const {rows}=await pool.query("SELECT config FROM elixe_guild_config WHERE guild_id=$1",[id]);
 const d=defaults(), c=rows[0]?.config??{};
 const result={...d,...c,modules:{...d.modules,...(c.modules??{})},thresholds:{...d.thresholds,...(c.thresholds??{})},trustedUserIds:Array.isArray(c.trustedUserIds)?[...new Set(c.trustedUserIds.filter(x=>/^[0-9]{15,22}$/.test(x)))].slice(0,100):[]};
 cacheConfig(id,result);
 return result;
}
export async function saveConfig(id,c){
 const d=defaults();
 const safe={...d,...c,modules:{...d.modules,...(c.modules??{})},thresholds:{...d.thresholds,...(c.thresholds??{})},trustedUserIds:[...new Set((c.trustedUserIds??[]).filter(x=>/^[0-9]{15,22}$/.test(x)))].slice(0,100)};
 await pool.query("INSERT INTO elixe_guild_config(guild_id,config) VALUES($1,$2::jsonb) ON CONFLICT(guild_id) DO UPDATE SET config=EXCLUDED.config,updated_at=NOW()",[id,JSON.stringify(safe)]);
 cacheConfig(id,safe);
 return safe;
}
export async function recordSecurityEvent(guildId,event){
 if(!pool)throw new Error("Elixe storage is not initialized.");
 const safe={
  kind:String(event.kind||"security_alert").slice(0,40),
  severity:["info","warning","critical"].includes(event.severity)?event.severity:"warning",
  title:String(event.title||"Security event").slice(0,160),
  summary:String(event.summary||"").slice(0,1200),
  actorId:/^\d{15,22}$/.test(String(event.actorId||""))?String(event.actorId):null,
  targetId:/^\d{15,22}$/.test(String(event.targetId||""))?String(event.targetId):null
 };
 const {rows}=await pool.query("INSERT INTO elixe_security_events(guild_id,kind,severity,title,summary,actor_id,target_id) VALUES($1,$2,$3,$4,$5,$6,$7) RETURNING id",[guildId,safe.kind,safe.severity,safe.title,safe.summary,safe.actorId,safe.targetId]);
 await pool.query("DELETE FROM elixe_security_events WHERE guild_id=$1 AND id NOT IN (SELECT id FROM elixe_security_events WHERE guild_id=$1 ORDER BY created_at DESC,id DESC LIMIT 500)",[guildId]);
 return rows[0]?.id;
}
export async function listSecurityEvents(guildId,limit=30){
 if(!pool)throw new Error("Elixe storage is not initialized.");
 const count=Math.max(1,Math.min(100,Number.isInteger(limit)?limit:30));
 const {rows}=await pool.query("SELECT id,kind,severity,title,summary,actor_id,target_id,created_at FROM elixe_security_events WHERE guild_id=$1 ORDER BY created_at DESC,id DESC LIMIT $2",[guildId,count]);
 return rows.map(row=>({id:String(row.id),kind:row.kind,severity:row.severity,title:row.title,summary:row.summary,actorId:row.actor_id,targetId:row.target_id,createdAt:row.created_at}));
}


const entitlementCache=new Map();
export async function getGuildEntitlement(guildId){
 if(!pool)throw new Error("Elixe storage is not initialized.");
 const id=String(guildId||"");
 if(!/^\d{17,20}$/.test(id))throw new Error("Invalid Discord server ID.");
 const cached=entitlementCache.get(id);
 if(cached&&cached.expiresAt>Date.now())return {...cached.value};
 const {rows}=await pool.query("SELECT plan_key,period_end FROM elixe_subscriptions WHERE guild_id=$1 AND status='active' AND (period_end IS NULL OR period_end>NOW()) ORDER BY created_at DESC,id DESC LIMIT 1",[id]);
 const row=rows[0];
 const value=row?{active:true,plan:row.plan_key==="pro"?"basic":row.plan_key,expiresAt:row.period_end}: {active:false,plan:"free",expiresAt:null};
 entitlementCache.set(id,{value,expiresAt:Date.now()+3000});
 return {...value};
}
function clearGuildEntitlement(guildId){entitlementCache.delete(String(guildId));}

const CODE_ALPHABET="ABCDEFGHJKLMNPQRSTUVWXYZ23456789";
const codeHash=code=>crypto.createHash("sha256").update(String(code).trim().toUpperCase()).digest("hex");
function makeCode(plan){
 const prefix=plan==="pro"?"BASIC":plan.toUpperCase();
 const bytes=crypto.randomBytes(16);let body="";
 for(const byte of bytes)body+=CODE_ALPHABET[byte%CODE_ALPHABET.length];
 return prefix+"-"+body.slice(0,4)+"-"+body.slice(4,8)+"-"+body.slice(8,12)+"-"+body.slice(12,16);
}
export async function createSubscriptionCodes({plan,count,durationDays,createdBy,expiresAt=null}){
 if(!pool)throw new Error("Elixe storage is not initialized.");
 const tier=String(plan||"").toLowerCase();
 if(!["pro","elite","enterprise"].includes(tier))throw new Error("Choose Pro, Elite or Enterprise.");
 if(!Number.isInteger(count)||count<1||count>100)throw new Error("Generate between 1 and 100 codes at a time.");
 if(!Number.isInteger(durationDays)||durationDays<0||durationDays>3650)throw new Error("Duration must be 0 (lifetime) to 3650 days.");
 if(!/^\d{17,20}$/.test(String(createdBy||"")))throw new Error("Invalid admin account.");
 const expiry=expiresAt?new Date(expiresAt):null;
 if(expiry&&(!Number.isFinite(expiry.getTime())||expiry.getTime()<=Date.now()))throw new Error("Code expiry must be a future date.");
 const client=await pool.connect(),created=[];
 try{
  await client.query("BEGIN");
  for(let i=0;i<count;i++){
   let code,hash;
   for(let attempt=0;attempt<5;attempt++){code=makeCode(tier);hash=codeHash(code);const exists=await client.query("SELECT 1 FROM elixe_subscription_codes WHERE code_hash=$1",[hash]);if(!exists.rowCount)break;code=null;}
   if(!code)throw new Error("Could not generate a unique code. Retry.");
   await client.query("INSERT INTO elixe_subscription_codes(code_hash,code_hint,plan_key,duration_days,created_by,expires_at) VALUES($1,$2,$3,$4,$5,$6)",[hash,code.slice(0,code.indexOf("-"))+"-••••-••••-••••-••••",tier,durationDays,createdBy,expiry]);
   created.push(code);
  }
  await client.query("COMMIT");return created;
 }catch(error){await client.query("ROLLBACK");throw error;}finally{client.release();}
}
export async function listSubscriptionCodes(limit=100){
 if(!pool)throw new Error("Elixe storage is not initialized.");
 const n=Math.max(1,Math.min(200,Number.isInteger(limit)?limit:100));
 const {rows}=await pool.query("SELECT id,code_hint,plan_key,duration_days,status,created_by,created_at,expires_at,redeemed_by,redeemed_guild_id,redeemed_at FROM elixe_subscription_codes ORDER BY created_at DESC LIMIT $1",[n]);
 return rows;
}
export async function revokeSubscriptionCode(id){
 if(!pool)throw new Error("Elixe storage is not initialized.");
 const {rows}=await pool.query("UPDATE elixe_subscription_codes SET status='revoked' WHERE id=$1 AND status='available' RETURNING id",[Number(id)]);
 return rows.length>0;
}
export async function redeemSubscriptionCode({code,userId,guildId}){
 if(!pool)throw new Error("Elixe storage is not initialized.");
 if(!/^\d{17,20}$/.test(String(userId||""))||!/^\d{17,20}$/.test(String(guildId||"")))throw new Error("Invalid Discord account or server.");
 const normalized=String(code||"").trim().replace(/^["']|["']$/g,"").toUpperCase();
 if(!/^(BASIC|ELITE|ENTERPRISE)-[A-Z2-9]{4}(?:-[A-Z2-9]{4}){3}$/.test(normalized))throw new Error("That code format is invalid.");
 const client=await pool.connect();
 try{
  await client.query("BEGIN");
  const found=await client.query("SELECT * FROM elixe_subscription_codes WHERE code_hash=$1 FOR UPDATE",[codeHash(normalized)]);
  const row=found.rows[0];
  if(!row){await client.query("ROLLBACK");throw new Error("Invalid code. Check it and try again.");}
  if(row.status!=="available"){await client.query("ROLLBACK");throw new Error("This code has already been used or revoked.");}
  if(row.expires_at&&new Date(row.expires_at).getTime()<=Date.now()){
   await client.query("UPDATE elixe_subscription_codes SET status='expired' WHERE code_hash=$1",[row.code_hash]);
   await client.query("COMMIT");throw new Error("This code has expired.");
  }
  await client.query("UPDATE elixe_subscriptions SET status='cancelled',updated_at=NOW() WHERE user_id=$1 AND guild_id=$2 AND status='active'",[userId,guildId]);
  const subscription=await client.query("INSERT INTO elixe_subscriptions(user_id,guild_id,plan_key,currency,status,provider,provider_customer_id,provider_subscription_id,period_start,period_end,grant_source,granted_by,grant_note) VALUES($1,$2,$3,'USD','active','code',$4,$5,NOW(),CASE WHEN $6=0 THEN NULL ELSE NOW()+($6::text||' days')::interval END,'code',$7,'Redeemed subscription code') RETURNING id,plan_key,period_end",[userId,guildId,row.plan_key,"code:"+row.code_hint,crypto.randomUUID(),row.duration_days,row.created_by]);
  await client.query("UPDATE elixe_subscription_codes SET status='redeemed',redeemed_by=$1,redeemed_guild_id=$2,redeemed_at=NOW(),subscription_id=$3 WHERE code_hash=$4",[userId,guildId,subscription.rows[0].id,row.code_hash]);
  await client.query("INSERT INTO elixe_subscription_audit(user_id,guild_id,plan_key,action,actor_id,note) VALUES($1,$2,$3,'redeem',$4,$5)",[userId,guildId,row.plan_key,userId,row.code_hint]);
  await client.query("COMMIT");
  clearGuildEntitlement(guildId);
  return {plan:subscription.rows[0].plan_key,expiresAt:subscription.rows[0].period_end,days:row.duration_days};
 }catch(error){await client.query("ROLLBACK").catch(()=>{});throw error;}finally{client.release();}
}

export async function closeStore(){configCache.clear();if(!pool)return;const current=pool;pool=undefined;await current.end();}
