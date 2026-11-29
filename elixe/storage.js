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
export async function closeStore(){configCache.clear();if(pool)await pool.end();}
