"""Guarded Python entry point with dashboard and shared Neon gateway lease."""
from __future__ import annotations

import asyncio
import logging
import os
import signal
import socket
import time
import uuid
from datetime import datetime, timezone

import uvicorn
from dotenv import load_dotenv

from .config import Settings
from .database import PostgresStore
from .bot import ParadoxPlusBot
from .dashboard import create_dashboard_app

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("paradoxplus.startup")

LEASE_KEY = "paradoxplus-discord-gateway"
LEASE_TTL_MS = 20_000
PRIMARY_ID_DEFAULT = "fc6f5e09-caa1-4d90-9375-484fac5fc50b"


async def run_active_instance(store: PostgresStore, settings: Settings, instance_id: str,
                              primary_id: str, is_primary: bool, lease: dict,
                              bot_ref: dict) -> None:
    bot = ParadoxPlusBot(store, settings.data_dir, settings.owner_id)
    bot_ref["bot"] = bot
    stop = asyncio.Event()
    gateway = None
    pulse = None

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
        if pulse is not None:
            pulse.cancel()
        await bot.close()
        if gateway is not None:
            gateway.cancel()
        await asyncio.gather(*(task for task in (gateway, pulse) if task is not None), return_exceptions=True)
        bot_ref.pop("bot", None)
        try:
            await store.release_lease(LEASE_KEY, instance_id, int(lease["epoch"]))
        except Exception:
            log.exception("Lease release failed; lease will expire automatically")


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
    bot_ref: dict = {}
    started_at = time.monotonic()
    current_task = asyncio.current_task()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, current_task.cancel)
        except (NotImplementedError, RuntimeError):
            pass

    async def reliability() -> dict:
        bot = bot_ref.get("bot")
        database_ok = await store.ping()
        uptime = max(0, int(time.monotonic() - started_at))
        return {
            "gateway": "Online" if bot and bot.is_ready() else "Offline",
            "database": "Online" if database_ok else "Offline",
            "uptime": f"{uptime // 3600}h {(uptime % 3600) // 60}m",
            "memoryMb": 0,
            "checkedAt": datetime.now(timezone.utc).isoformat(),
            "host": instance_label,
            "lease": "Active" if bot else "Standby",
            "uptimeTarget": "99%",
        }

    dashboard = uvicorn.Server(uvicorn.Config(
        create_dashboard_app(bot_ref, reliability), host=settings.host, port=settings.port,
        log_level="warning", access_log=False,
    ))
    dashboard_task = asyncio.create_task(dashboard.serve(), name="dashboard-server")
    try:
        if not await store.ping():
            raise RuntimeError("PostgreSQL health check failed; gateway startup is blocked")
        while True:
            if is_primary:
                await store.announce_primary(primary_id)
            elif await store.primary_is_fresh(primary_id, 15_000):
                log.info("STANDBY — primary instance is present; waiting.")
                await asyncio.sleep(5)
                continue
            try:
                lease = await store.acquire_lease(LEASE_KEY, instance_id, LEASE_TTL_MS)
                if lease is None:
                    log.info("STANDBY — another host owns the gateway lease; retrying in 5 seconds.")
                    await asyncio.sleep(5)
                    continue
                await run_active_instance(store, settings, instance_id, primary_id, is_primary, lease, bot_ref)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Active gateway cycle failed; retrying after lease-safe delay.")
                await asyncio.sleep(5)
    finally:
        dashboard.should_exit = True
        dashboard_task.cancel()
        await asyncio.gather(dashboard_task, return_exceptions=True)
        await store.close()


if __name__ == "__main__":
    asyncio.run(main())
