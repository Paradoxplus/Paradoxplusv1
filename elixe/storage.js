import pg from "pg";
const { Pool } = pg;
let pool;
const configCache = new Map();
const CACHE_TTL_MS = 3000;
const cacheConfig = (id, value) => configCache.set(id, { value: structuredClone(value), expiresAt: Date.now() + CACHE_TTL_MS });
export const defaults = () => ({version:1,logChannelId:null,trustedUserIds:[],modules:{antiNuke:true,joinProtection:true,auditMonitoring:true},thresholds:{actions:3,seconds:12,joins:8,joinSeconds:15},lockdownActive:false,lockdownSnapshots:[]});
export async function initStore(){
 if(!process.env.DATABASE_URL) throw new Error("DATABASE_URL is required; refusing to start without durable config.");
 pool=new Pool({connectionString:process.env.DATABASE_URL,max:5,connectionTimeoutMillis:8000});
 await pool.query("SELECT 1");
 await pool.query("CREATE TABLE IF NOT EXISTS elixe_guild_config(guild_id TEXT PRIMARY KEY,config JSONB NOT NULL,updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())");
 await pool.query("CREATE TABLE IF NOT EXISTS elixe_security_events(id BIGSERIAL PRIMARY KEY,guild_id TEXT NOT NULL,kind TEXT NOT NULL,severity TEXT NOT NULL,title TEXT NOT NULL,summary TEXT NOT NULL,actor_id TEXT,target_id TEXT,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW())");
 await pool.query("CREATE INDEX IF NOT EXISTS elixe_security_events_guild_created_idx ON elixe_security_events(guild_id,created_at DESC)");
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
  actorId:/^\\d{15,22}$/.test(String(event.actorId||""))?String(event.actorId):null,
  targetId:/^\\d{15,22}$/.test(String(event.targetId||""))?String(event.targetId):null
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
export async function closeStore(){configCache.clear();if(pool)await pool.end();}
