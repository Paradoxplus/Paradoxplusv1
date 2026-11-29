"""PostgreSQL persistence for Paradoxplus; schema-compatible with recruitment.js."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
import asyncpg


def _json_value(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return value
    return value


def _json_safe(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return _json_value(value)


class PostgresStore:
    def __init__(self, dsn: str) -> None:
        if not dsn:
            raise RuntimeError("DATABASE_URL is required")
        self.dsn = dsn
        self.pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        if self.pool is not None:
            return
        self.pool = await asyncpg.create_pool(
            dsn=self.dsn, min_size=1, max_size=5, command_timeout=30,
            server_settings={"application_name": "paradoxplus-python"},
        )
        try:
            async with self.pool.acquire() as conn:
                await conn.execute("SELECT 1")
                await conn.execute("""CREATE TABLE IF NOT EXISTS recruitment_records (
                    id BIGSERIAL PRIMARY KEY, guild_id TEXT NOT NULL, recruit_id TEXT NOT NULL,
                    recruiter_id TEXT NOT NULL, recruited_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
                    source TEXT NOT NULL DEFAULT 'manual', original_nickname TEXT,
                    nickname_saved BOOLEAN NOT NULL DEFAULT FALSE, UNIQUE (guild_id, recruit_id))""")
                await conn.execute("ALTER TABLE recruitment_records ADD COLUMN IF NOT EXISTS original_nickname TEXT")
                await conn.execute("ALTER TABLE recruitment_records ADD COLUMN IF NOT EXISTS nickname_saved BOOLEAN NOT NULL DEFAULT FALSE")
                await conn.execute("CREATE INDEX IF NOT EXISTS recruitment_records_guild_date_idx ON recruitment_records (guild_id, recruited_at DESC)")
                await conn.execute("CREATE INDEX IF NOT EXISTS recruitment_records_recruiter_idx ON recruitment_records (guild_id, recruiter_id, recruited_at DESC)")
                await conn.execute("""CREATE TABLE IF NOT EXISTS message_archive (
                    message_id TEXT PRIMARY KEY, guild_id TEXT NOT NULL, channel_id TEXT NOT NULL,
                    channel_name TEXT, author_id TEXT, author_tag TEXT, content TEXT NOT NULL DEFAULT '',
                    attachments JSONB NOT NULL DEFAULT '[]'::jsonb, embeds JSONB NOT NULL DEFAULT '[]'::jsonb,
                    stickers JSONB NOT NULL DEFAULT '[]'::jsonb, created_at TIMESTAMPTZ, edited_at TIMESTAMPTZ,
                    archived_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), deleted_at TIMESTAMPTZ,
                    message_url TEXT, event_type TEXT NOT NULL DEFAULT 'create')""")
                await conn.execute("CREATE INDEX IF NOT EXISTS message_archive_guild_channel_date_idx ON message_archive (guild_id, channel_id, created_at DESC)")
                await conn.execute("CREATE INDEX IF NOT EXISTS message_archive_deleted_idx ON message_archive (guild_id, channel_id, deleted_at) WHERE deleted_at IS NOT NULL")
                await conn.execute("""CREATE TABLE IF NOT EXISTS public.paradoxplus_bot_state (
                    state_key TEXT PRIMARY KEY, state_json JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")
                await conn.execute("""CREATE TABLE IF NOT EXISTS public.paradoxplus_bot_lease (
                    lease_key TEXT PRIMARY KEY, owner_id TEXT NOT NULL, epoch BIGINT NOT NULL DEFAULT 1,
                    expires_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW())""")
        except Exception:
            await self.close()
            raise

    def _pool(self) -> asyncpg.Pool:
        if self.pool is None:
            raise RuntimeError("PostgreSQL is not connected")
        return self.pool

    async def ping(self) -> bool:
        try:
            await self._pool().execute("SELECT 1")
            return True
        except Exception:
            return False

    async def load_state(self, key: str) -> Any:
        row = await self._pool().fetchrow("SELECT state_json FROM public.paradoxplus_bot_state WHERE state_key=$1", key)
        return _json_value(row["state_json"]) if row else None

    async def save_state(self, key: str, value: Any) -> None:
        await self._pool().execute("""INSERT INTO public.paradoxplus_bot_state(state_key,state_json,updated_at)
            VALUES($1,$2::jsonb,NOW()) ON CONFLICT(state_key) DO UPDATE
            SET state_json=EXCLUDED.state_json,updated_at=NOW()""", key, json.dumps(value))

    async def announce_primary(self, primary_id: str) -> None:
        await self.save_state("primary-presence:" + primary_id, {"primaryId": primary_id})

    async def primary_is_fresh(self, primary_id: str, freshness_ms: int = 15000) -> bool:
        row = await self._pool().fetchrow("""SELECT updated_at > NOW() - ($2::bigint * INTERVAL '1 millisecond') AS fresh
            FROM public.paradoxplus_bot_state WHERE state_key=$1""", "primary-presence:" + primary_id, freshness_ms)
        return bool(row and row["fresh"])

    async def acquire_lease(self, key: str, owner: str, ttl_ms: int = 20000) -> dict[str, Any] | None:
        row = await self._pool().fetchrow("""INSERT INTO public.paradoxplus_bot_lease
            (lease_key,owner_id,epoch,expires_at,updated_at)
            VALUES($1,$2,1,NOW()+($3::bigint*INTERVAL '1 millisecond'),NOW())
            ON CONFLICT(lease_key) DO UPDATE SET owner_id=EXCLUDED.owner_id,
            epoch=CASE WHEN public.paradoxplus_bot_lease.owner_id=EXCLUDED.owner_id
                THEN public.paradoxplus_bot_lease.epoch ELSE public.paradoxplus_bot_lease.epoch+1 END,
            expires_at=EXCLUDED.expires_at,updated_at=NOW()
            WHERE public.paradoxplus_bot_lease.expires_at<=NOW()
               OR public.paradoxplus_bot_lease.owner_id=EXCLUDED.owner_id
            RETURNING owner_id,epoch,expires_at""", key, owner, ttl_ms)
        return dict(row) if row else None

    async def renew_lease(self, key: str, owner: str, epoch: int, ttl_ms: int = 20000) -> bool:
        status = await self._pool().execute("""UPDATE public.paradoxplus_bot_lease
            SET expires_at=NOW()+($4::bigint*INTERVAL '1 millisecond'),updated_at=NOW()
            WHERE lease_key=$1 AND owner_id=$2 AND epoch=$3 AND expires_at>NOW()""", key, owner, epoch, ttl_ms)
        return status.endswith(" 1")

    async def release_lease(self, key: str, owner: str, epoch: int) -> bool:
        status = await self._pool().execute("""UPDATE public.paradoxplus_bot_lease SET expires_at=NOW(),updated_at=NOW()
            WHERE lease_key=$1 AND owner_id=$2 AND epoch=$3""", key, owner, epoch)
        return status.endswith(" 1")

    async def record_recruit(self, guild_id: str, recruit_id: str, recruiter_id: str,
                             source: str = "manual", original_nickname: str | None = None) -> dict[str, Any]:
        row = await self._pool().fetchrow("""INSERT INTO recruitment_records
            (guild_id,recruit_id,recruiter_id,source,original_nickname,nickname_saved)
            VALUES($1,$2,$3,$4,$5,TRUE) ON CONFLICT(guild_id,recruit_id) DO NOTHING
            RETURNING id,recruited_at""", guild_id, recruit_id, recruiter_id, source, original_nickname)
        total = await self._pool().fetchval("SELECT COUNT(*)::int FROM recruitment_records WHERE guild_id=$1", guild_id)
        return {"duplicate": row is None, "total": total, "record": dict(row) if row else None}

    async def remove_recruit(self, guild_id: str, recruit_id: str) -> dict[str, Any] | None:
        row = await self._pool().fetchrow("""DELETE FROM recruitment_records
            WHERE guild_id=$1 AND recruit_id=$2
            RETURNING recruiter_id,original_nickname,nickname_saved,recruited_at""", guild_id, recruit_id)
        return dict(row) if row else None

    async def recruit_stats(self, guild_id: str, recruiter_id: str) -> dict[str, Any]:
        row = await self._pool().fetchrow("""SELECT COUNT(*)::int AS total,
            COUNT(*) FILTER(WHERE recruited_at>=NOW()-INTERVAL '7 days')::int AS last_7_days,
            COUNT(*) FILTER(WHERE recruited_at>=NOW()-INTERVAL '30 days')::int AS last_30_days,
            MAX(recruited_at) AS latest FROM recruitment_records WHERE guild_id=$1 AND recruiter_id=$2""",
            guild_id, recruiter_id)
        return dict(row)

    async def recruit_leaderboard(self, guild_id: str, period: str = "all") -> list[dict[str, Any]]:
        intervals = {"daily": "1 day", "weekly": "7 days", "monthly": "30 days"}
        interval = intervals.get(period)
        if interval:
            rows = await self._pool().fetch("""SELECT recruiter_id,COUNT(*)::int AS total FROM recruitment_records
                WHERE guild_id=$1 AND recruited_at>=NOW()-$2::interval
                GROUP BY recruiter_id ORDER BY total DESC,recruiter_id ASC LIMIT 10""", guild_id, interval)
        else:
            rows = await self._pool().fetch("""SELECT recruiter_id,COUNT(*)::int AS total FROM recruitment_records
                WHERE guild_id=$1 GROUP BY recruiter_id ORDER BY total DESC,recruiter_id ASC LIMIT 10""", guild_id)
        return [dict(row) for row in rows]

    async def archive_message(self, message: Any, event_type: str = "create") -> bool:
        guild = getattr(message, "guild", None)
        if guild is None or getattr(message, "id", None) is None:
            return False
        author = getattr(message, "author", None)
        channel = getattr(message, "channel", None)
        attachments = [{
            "id": str(item.id), "name": getattr(item, "filename", None),
            "url": getattr(item, "url", None), "contentType": getattr(item, "content_type", None),
            "size": getattr(item, "size", None), "width": getattr(item, "width", None),
            "height": getattr(item, "height", None), "spoiler": bool(getattr(item, "is_spoiler", lambda: False)())
        } for item in getattr(message, "attachments", [])]
        embeds = [item.to_dict() for item in getattr(message, "embeds", [])]
        stickers = [{"id": str(item.id), "name": item.name, "url": str(item.url)} for item in getattr(message, "stickers", [])]
        if event_type == "delete" and author is None:
            status = await self._pool().execute("""UPDATE message_archive SET deleted_at=NOW(),event_type='delete'
                WHERE message_id=$1 AND guild_id=$2""", str(message.id), str(guild.id))
            return status.endswith(" 1")
        await self._pool().execute("""INSERT INTO message_archive
            (message_id,guild_id,channel_id,channel_name,author_id,author_tag,content,attachments,embeds,stickers,
             created_at,edited_at,archived_at,deleted_at,message_url,event_type)
            VALUES($1,$2,$3,$4,$5,$6,$7,$8::jsonb,$9::jsonb,$10::jsonb,$11,$12,NOW(),
             CASE WHEN $13='delete' THEN NOW() ELSE NULL END,$14,$13)
            ON CONFLICT(message_id) DO UPDATE SET
             channel_name=COALESCE(EXCLUDED.channel_name,message_archive.channel_name),
             author_id=COALESCE(EXCLUDED.author_id,message_archive.author_id),
             author_tag=COALESCE(EXCLUDED.author_tag,message_archive.author_tag),
             content=CASE WHEN EXCLUDED.content<>'' THEN EXCLUDED.content ELSE message_archive.content END,
             attachments=CASE WHEN EXCLUDED.attachments<>'[]'::jsonb THEN EXCLUDED.attachments ELSE message_archive.attachments END,
             embeds=CASE WHEN EXCLUDED.embeds<>'[]'::jsonb THEN EXCLUDED.embeds ELSE message_archive.embeds END,
             stickers=CASE WHEN EXCLUDED.stickers<>'[]'::jsonb THEN EXCLUDED.stickers ELSE message_archive.stickers END,
             edited_at=COALESCE(EXCLUDED.edited_at,message_archive.edited_at),
             deleted_at=CASE WHEN EXCLUDED.event_type='delete' THEN NOW() ELSE message_archive.deleted_at END,
             message_url=COALESCE(EXCLUDED.message_url,message_archive.message_url),event_type=EXCLUDED.event_type""",
            str(message.id), str(guild.id), str(channel.id), getattr(channel, "name", None),
            str(author.id) if author else None,
            (str(author) if author else None), getattr(message, "content", "") or "",
            json.dumps(attachments), json.dumps(embeds), json.dumps(stickers),
            getattr(message, "created_at", None), getattr(message, "edited_at", None),
            event_type, getattr(message, "jump_url", None))
        return True

    async def archived_channel_messages(self, guild_id: str, channel_id: str,
                                        deleted_only: bool = False, limit: int = 1000) -> list[dict[str, Any]]:
        safe_limit = max(1, min(1000, int(limit or 1000)))
        rows = await self._pool().fetch("""SELECT message_id,author_id,author_tag,content,attachments,embeds,stickers,
            created_at,edited_at,deleted_at,message_url FROM message_archive
            WHERE guild_id=$1 AND channel_id=$2 AND ($3::boolean=FALSE OR deleted_at IS NOT NULL)
            ORDER BY created_at ASC NULLS LAST LIMIT $4""", guild_id, channel_id, deleted_only, safe_limit)
        return [{**dict(row), "attachments": _json_value(row["attachments"]),
                 "embeds": _json_value(row["embeds"]), "stickers": _json_value(row["stickers"])} for row in rows]

    async def export_snapshot(self) -> dict[str, Any]:
        tables = []
        for name in ("recruitment_records", "message_archive"):
            exists = await self._pool().fetchval("""SELECT EXISTS(SELECT 1 FROM information_schema.tables
                WHERE table_schema='public' AND table_name=$1)""", name)
            if not exists:
                continue
            columns = await self._pool().fetch("""SELECT column_name,data_type,udt_name,is_nullable,column_default,ordinal_position
                FROM information_schema.columns WHERE table_schema='public' AND table_name=$1 ORDER BY ordinal_position""", name)
            rows = await self._pool().fetch('SELECT * FROM public."' + name + '"')
            tables.append({"schema": "public", "name": name, "columns": [dict(x) for x in columns],
                           "rows": [{k: _json_safe(v) for k, v in dict(row).items()} for row in rows]})
        return {"format": "paradoxplus-postgresql-json-v1",
                "exportedAt": datetime.now(timezone.utc).isoformat(), "tables": tables}

    async def import_snapshot(self, snapshot: dict[str, Any]) -> dict[str, int]:
        if not isinstance(snapshot, dict) or snapshot.get("format") != "paradoxplus-postgresql-json-v1" or not isinstance(snapshot.get("tables"), list):
            raise ValueError("This is not a supported Paradoxplus PostgreSQL backup.")
        rules = {
            "recruitment_records": {"id","guild_id","recruit_id","recruiter_id","recruited_at","source","original_nickname","nickname_saved"},
            "message_archive": {"message_id","guild_id","channel_id","channel_name","author_id","author_tag","content","attachments","embeds","stickers","created_at","edited_at","archived_at","deleted_at","message_url","event_type"},
        }
        internal = {"paradoxplus_bot_state","paradoxplus_bot_lease","paradoxplus_migration_state"}
        selected = [t for t in snapshot["tables"] if isinstance(t,dict) and t.get("schema")=="public" and t.get("name") in rules]
        unknown = [t for t in snapshot["tables"] if not isinstance(t,dict) or t.get("schema")!="public" or (t.get("name") not in rules and t.get("name") not in internal)]
        if unknown:
            raise ValueError("Backup contains unknown tables; restore stopped to protect the database.")
        for table in selected:
            cols = [c.get("column_name") for c in table.get("columns",[]) if isinstance(c,dict)]
            if not cols or any(c not in rules[table["name"]] for c in cols) or not isinstance(table.get("rows"),list):
                raise ValueError("Backup has unsupported columns or rows for " + table["name"])
        if not selected:
            return {"restored": 0, "tables": 0}
        restored = 0
        async with self._pool().acquire() as conn:
            async with conn.transaction():
                for table in selected:
                    name = table["name"]
                    await conn.execute("TRUNCATE TABLE public." + name + (" RESTART IDENTITY" if name=="recruitment_records" else ""))
                    for row in table["rows"]:
                        if not isinstance(row,dict):
                            raise ValueError("Invalid database backup row")
                        cols = [c for c in rules[name] if c in row]
                        if not cols:
                            continue
                        vals = [json.dumps(row[c]) if c in {"attachments","embeds","stickers"} and row[c] is not None else row[c] for c in cols]
                        casts = ["$"+str(i+1)+"::jsonb" if c in {"attachments","embeds","stickers"} else "$"+str(i+1) for i,c in enumerate(cols)]
                        await conn.execute("INSERT INTO public."+name+" ("+",".join('"'+c+'"' for c in cols)+") VALUES ("+",".join(casts)+")", *vals)
                        restored += 1
                if any(t["name"]=="recruitment_records" for t in selected):
                    await conn.execute("SELECT setval(pg_get_serial_sequence('public.recruitment_records','id'),COALESCE((SELECT MAX(id) FROM public.recruitment_records),1),EXISTS(SELECT 1 FROM public.recruitment_records))")
        return {"restored": restored, "tables": len(selected)}

    async def close(self) -> None:
        if self.pool is not None:
            await self.pool.close()
            self.pool = None
