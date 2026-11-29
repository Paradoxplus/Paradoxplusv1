"""Guarded Python entry point with the shared Neon gateway lease."""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
import uuid

from dotenv import load_dotenv

from .config import Settings
from .database import PostgresStore
from .bot import ParadoxPlusBot

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("paradoxplus.startup")

LEASE_KEY = "paradoxplus-discord-gateway"
LEASE_TTL_MS = 20_000
PRIMARY_ID_DEFAULT = "fc6f5e09-caa1-4d90-9375-484fac5fc50b"


async def run_active_instance(store: PostgresStore, settings: Settings, instance_id: str,
                              primary_id: str, is_primary: bool) -> None:
    bot = ParadoxPlusBot(store, settings.data_dir, settings.owner_id)
    lease = None
    stop = asyncio.Event()

    async def heartbeat() -> None:
        nonlocal lease
        while not stop.is_set():
            await asyncio.sleep(5)
            if stop.is_set():
                return
            try:
                if not is_primary and await store.primary_is_fresh(primary_id, 15_000):
                    log.warning("Primary instance returned; disconnecting standby gateway.")
                    await bot.close()
                    return
                if not await store.renew_lease(LEASE_KEY, instance_id, int(lease["epoch"]), LEASE_TTL_MS):
                    raise RuntimeError("Gateway lease expired or was fenced by another instance")
                if is_primary:
                    await store.announce_primary(primary_id)
            except Exception:
                log.exception("Gateway lease heartbeat failed; disconnecting immediately")
                await bot.close()
                raise

    try:
        await bot.load_database()
        log.info("ACTIVE — gateway lease epoch %s acquired", lease["epoch"])
        gateway_task = asyncio.create_task(bot.start(settings.discord_token), name="discord-gateway")
        heartbeat_task = asyncio.create_task(heartbeat(), name="gateway-lease-heartbeat")
        done, pending = await asyncio.wait(
            {gateway_task, heartbeat_task}, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            error = task.exception()
            if error:
                raise error
        if heartbeat_task in done and not gateway_task.done():
            await bot.close()
            raise RuntimeError("Lease heartbeat stopped unexpectedly")
    finally:
        stop.set()
        await bot.close()
        if lease is not None:
            try:
                await store.release_lease(LEASE_KEY, instance_id, int(lease["epoch"]))
                log.info("Gateway lease released.")
            except Exception:
                log.exception("Could not release lease; it will expire automatically.")


async def main() -> None:
    load_dotenv()
    settings = Settings.from_env()
    if not settings.migration_enabled:
        raise RuntimeError(
            "Python migration is deliberately disabled. Enable it only after command, dashboard, "
            "database, and failover parity tests pass."
        )
    if not settings.database_url:
        raise RuntimeError("DATABASE_URL is required; refusing to start without shared PostgreSQL")

    primary_id = os.getenv("BOT_PRIMARY_INSTANCE_ID") or os.getenv("RAILWAY_SERVICE_ID") or PRIMARY_ID_DEFAULT
    instance_label = os.getenv("BOT_INSTANCE_ID") or os.getenv("RAILWAY_SERVICE_ID") or socket.gethostname() or "paradoxplus"
    instance_id = instance_label + ":" + str(uuid.uuid4())
    is_primary = instance_label == primary_id
    store = PostgresStore(settings.database_url)
    await store.connect()
    try:
        if not await store.ping():
            raise RuntimeError("PostgreSQL health check failed; gateway startup is blocked")
        while True:
            try:
                if is_primary:
                    await store.announce_primary(primary_id)
                elif await store.primary_is_fresh(primary_id, 15_000):
                    log.info("STANDBY — primary instance is present; waiting.")
                    await asyncio.sleep(5)
                    continue

                lease = await store.acquire_lease(LEASE_KEY, instance_id, LEASE_TTL_MS)
                if lease is None:
                    log.info("STANDBY — another host owns the gateway lease; retrying in 5 seconds.")
                    await asyncio.sleep(5)
                    continue
                # Pass the exact epoch into the active lifecycle; no gateway starts without it.
                await run_active_instance_with_lease(store, settings, instance_id, primary_id, is_primary, lease)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Active gateway cycle failed; retrying after lease-safe delay.")
                await asyncio.sleep(5)
    finally:
        await store.close()


async def run_active_instance_with_lease(store: PostgresStore, settings: Settings, instance_id: str,
                                         primary_id: str, is_primary: bool, lease: dict) -> None:
    bot = ParadoxPlusBot(store, settings.data_dir, settings.owner_id)
    stop = asyncio.Event()

    async def heartbeat() -> None:
        while not stop.is_set():
            await asyncio.sleep(5)
            if stop.is_set():
                return
            if not is_primary and await store.primary_is_fresh(primary_id, 15_000):
                log.warning("Primary returned; standby is disconnecting before releasing its lease.")
                await bot.close()
                return
            renewed = await store.renew_lease(LEASE_KEY, instance_id, int(lease["epoch"]), LEASE_TTL_MS)
            if not renewed:
                await bot.close()
                raise RuntimeError("Gateway lease lost; Discord connection closed")
            if is_primary:
                await store.announce_primary(primary_id)

    try:
        await bot.load_database()
        log.info("ACTIVE — gateway lease epoch %s acquired", lease["epoch"])
        gateway = asyncio.create_task(bot.start(settings.discord_token), name="discord-gateway")
        pulse = asyncio.create_task(heartbeat(), name="gateway-lease-heartbeat")
        done, pending = await asyncio.wait({gateway, pulse}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        for task in done:
            error = task.exception()
            if error:
                raise error
        if pulse in done and not gateway.done():
            await bot.close()
    finally:
        stop.set()
        await bot.close()
        try:
            await store.release_lease(LEASE_KEY, instance_id, int(lease["epoch"]))
        except Exception:
            log.exception("Lease release failed; lease will expire automatically")


if __name__ == "__main__":
    asyncio.run(main())
