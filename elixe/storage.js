import pg from "pg";
const { Pool } = pg;
let pool;
const configCache = new Map();
export const defaults = () => ({version:1,logChannelId:null,trustedUserIds:[],thresholds:{actions:3,seconds:12,joins:8,joinSeconds:15},lockdownActive:false,lockdownSnapshots:[]});
export async function initStore(){
 if(!process.env.DATABASE_URL) throw new Error("DATABASE_URL is required; refusing to start without durable config.");
 pool=new Pool({connectionString:process.env.DATABASE_URL,max:5,connectionTimeoutMillis:8000});
 await pool.query("SELECT 1");
 await pool.query("CREATE TABLE IF NOT EXISTS elixe_guild_config(guild_id TEXT PRIMARY KEY,config JSONB NOT NULL,updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())");
}
export async function getConfig(id){
 const cached=configCache.get(id);
 if(cached)return structuredClone(cached);
 const {rows}=await pool.query("SELECT config FROM elixe_guild_config WHERE guild_id=$1",[id]);
 const d=defaults(), c=rows[0]?.config??{};
 const result={...d,...c,thresholds:{...d.thresholds,...(c.thresholds??{})},trustedUserIds:Array.isArray(c.trustedUserIds)?[...new Set(c.trustedUserIds.filter(x=>/^\d{15,22}$/.test(x)))].slice(0,100):[]};
 configCache.set(id,structuredClone(result));
 return result;
}
export async function saveConfig(id,c){
 const safe={...defaults(),...c,trustedUserIds:[...new Set((c.trustedUserIds??[]).filter(x=>/^\d{15,22}$/.test(x)))].slice(0,100)};
 await pool.query("INSERT INTO elixe_guild_config(guild_id,config) VALUES($1,$2::jsonb) ON CONFLICT(guild_id) DO UPDATE SET config=EXCLUDED.config,updated_at=NOW()",[id,JSON.stringify(safe)]);
 configCache.set(id,structuredClone(safe));
 return safe;
}
export async function closeStore(){configCache.clear();if(pool)await pool.end();}
