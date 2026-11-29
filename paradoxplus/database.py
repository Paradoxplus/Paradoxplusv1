"""PostgreSQL persistence and fenced gateway lease matching recruitment.js semantics."""
from __future__ import annotations

import json
from typing import Any
import asyncpg


class PostgresStore:
    def __init__(self, dsn: str) -> None:
        if not dsn:
            raise RuntimeError("DATABASE_URL is required")
        self.dsn = dsn
        self.pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        self.pool = await asyncpg.create_pool(
            dsn=self.dsn, min_size=1, max_size=5, command_timeout=30,
            server_settings={"application_name": "paradoxplus-python"},
        )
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

    def _pool(self) -> asyncpg.Pool:
        if self.pool is None:
            raise RuntimeError("PostgreSQL is not connected")
        return self.pool

    async def load_state(self, key: str) -> dict[str, Any] | None:
        row = await self._pool().fetchrow("SELECT state_json FROM public.paradoxplus_bot_state WHERE state_key=$1", key)
        if row is None:
            return None
        value = row["state_json"]
        return json.loads(value) if isinstance(value, str) else value

    async def save_state(self, key: str, value: dict[str, Any]) -> None:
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
        result = await self._pool().execute("""UPDATE public.paradoxplus_bot_lease
            SET expires_at=NOW()+($4::bigint*INTERVAL '1 millisecond'),updated_at=NOW()
            WHERE lease_key=$1 AND owner_id=$2 AND epoch=$3 AND expires_at>NOW()""", key, owner, epoch, ttl_ms)
        return result.endswith("1")

    async def release_lease(self, key: str, owner: str, epoch: int) -> bool:
        result = await self._pool().execute("""UPDATE public.paradoxplus_bot_lease SET expires_at=NOW(),updated_at=NOW()
            WHERE lease_key=$1 AND owner_id=$2 AND epoch=$3""", key, owner, epoch)
        return result.endswith("1")

    async def close(self) -> None:
        if self.pool is not None:
            await self.pool.close()
            self.pool = None
